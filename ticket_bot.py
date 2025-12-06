from selenium import webdriver
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.firefox.service import Service as FirefoxService
from selenium.webdriver.firefox.options import Options as FirefoxOptions
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait, Select
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException,
    NoSuchElementException,
    StaleElementReferenceException,
    ElementClickInterceptedException,
    ElementNotInteractableException,
)
import time
import os
import re
import base64
import requests
import threading
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple
from urllib.parse import urljoin

# 抑制 onnxruntime 的警告输出（在导入 ddddocr 之前设置）
# 这个环境变量可以抑制 onnxruntime 的日志输出，包括形状不匹配的警告
# 注意：如果警告仍然出现，建议升级 ddddocr: pip install --upgrade ddddocr
os.environ.setdefault('ORT_LOGGING_LEVEL', '3')  # 3 = ERROR, 4 = FATAL (只显示错误和致命错误)

# 修复 Pillow 10.0.0+ 版本中 ANTIALIAS 被移除的问题
# 在导入 ddddocr 之前应用此补丁，因为 ddddocr 内部可能使用 PIL.Image.ANTIALIAS
try:
    from PIL import Image
    # 如果 ANTIALIAS 不存在，添加兼容性属性
    if not hasattr(Image, 'ANTIALIAS'):
        # 在 Pillow 10.0.0+ 中，使用 LANCZOS 替代 ANTIALIAS
        if hasattr(Image, 'Resampling'):
            Image.ANTIALIAS = Image.Resampling.LANCZOS
        elif hasattr(Image, 'LANCZOS'):
            Image.ANTIALIAS = Image.LANCZOS
except ImportError:
    pass  # PIL 未安装，跳过补丁


class NonBrowser:
    """非浏览器请求辅助类，用于获取验证码"""
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        })
    
    def set_cookies(self, cookies):
        """设置 cookies"""
        for cookie in cookies:
            self.session.cookies.set(cookie['name'], cookie['value'], domain=cookie.get('domain', ''))
    
    def request_captcha(self, captcha_url: str) -> Optional[bytes]:
        """请求验证码图片"""
        try:
            response = self.session.get(captcha_url, timeout=5)
            if response.status_code == 200:
                return response.content
        except Exception as e:
            print(f"⚠️ 获取验证码失败: {str(e)}")
        return None


class TicketBot:
    """抢票程序总管理器"""
    
    def __init__(self, base_url: str, target_date: str, preferred_areas: List[int], ticket_count: int = 1, 
                 ocr_captcha_with_submit: bool = True, ocr_captcha_force_submit: bool = False,
                 headless: bool = False, browser: str = "chrome", negative_text: str = "",
                 target_game_name: str = "", specific_game: bool = True):
        """
        初始化抢票机器人
        
        Args:
            base_url: 抢票网址，例如: https://tixcraft.com/activity/detail/26_energy
            target_date: 目标日期，例如: 2026/01/10 (六)  19:30
            preferred_areas: 优先选择的区域数字数组，例如: [4200, 3800, 3200]，从最优先开始
            ticket_count: 要购买的票数，例如: 2
            ocr_captcha_with_submit: 如果 OCR 识别成功，是否自动提交表单
            ocr_captcha_force_submit: 如果 OCR 识别失败，是否强制重新识别
            headless: 是否使用无头模式（不显示浏览器窗口）
            browser: 使用的浏览器，可选 "chrome" 或 "firefox"
            negative_text: 區域文字中如果包含此「關鍵字」則跳過；可用逗號分隔多個關鍵字，
                           例如: "身障, 優先, VIP"
            target_game_name: 目标场次名称，例如: "TWICE＜THIS IS FOR＞WORLD TOUR IN TAIPEI"
            specific_game: 是否选择特定场次（True=特定场次，False=不特定场次，选择第一个可用的）
        """
        self.base_url = base_url
        self.target_date = target_date
        self.target_game_name = target_game_name.strip() if target_game_name else ""
        self.specific_game = specific_game
        self.preferred_areas = preferred_areas
        self.ticket_count = ticket_count
        self.ocr_captcha_with_submit = ocr_captcha_with_submit
        self.ocr_captcha_force_submit = ocr_captcha_force_submit
        self.headless = headless
        self.browser = browser.lower()
        # 負面文字：允許用逗號分隔多個關鍵字，例如 "身障, 優先, VIP"
        self.negative_text = negative_text.strip() if negative_text else ""
        self.negative_keywords = [
            kw.strip() for kw in self.negative_text.split(",")
            if kw and kw.strip()
        ]
        self.driver = None
        self.ocr = None
        self.previous_captcha_answer = None
        self.is_paused = False
        self.pause_event = threading.Event()
        self.pause_event.set()  # 初始状态为继续
        self.gui_continue_event = None  # GUI 继续事件，由 GUI 设置
        self.restart_from_step1 = False  # 标志：是否从步骤1开始（跳过步骤0）
        self.gui_callback = None  # GUI 回调函数，用于更新GUI界面
        self.area_selection_url = None  # 区域选择页面URL（步骤3完成后保存）
        # 保存所有「Find tickets / 立即訂購」按钮的链接列表（每次进入步骤3会重置）
        # 结构示例: [{'time': '2026/03/20 (Fri.) 19:00', 'name': 'XXX', 'url': 'https://...'}, ...]
        self.find_tickets_links: List[dict] = []
        self._init_driver()
        self._init_ocr()
        self._init_hotkeys()
        
    def _init_driver(self):
        """初始化 WebDriver（支持 Chrome 或 Firefox）"""
        script_dir = Path(__file__).parent
        
        if self.browser == "firefox":
            self._init_firefox_driver(script_dir)
        else:
            self._init_chrome_driver(script_dir)
        
        self.driver.maximize_window()
    
    def _init_ocr(self):
        """初始化 OCR 识别器"""
        try:
            # 抑制 onnxruntime 的警告（包括形状不匹配警告）
            import warnings
            warnings.filterwarnings('ignore', category=UserWarning, module='onnxruntime')
            warnings.filterwarnings('ignore', message='.*Expected shape.*does not match.*')
            
            import ddddocr
            self.ocr = ddddocr.DdddOcr()
            print("✅ ddddocr 已初始化")
        except ImportError:
            print("⚠️ ddddocr 未安装，将使用手动输入验证码")
            print("💡 安装方法: pip install ddddocr")
            self.ocr = None
        except Exception as e:
            print(f"⚠️ OCR 初始化失败: {str(e)}")
            self.ocr = None
    
    def _init_hotkeys(self):
        """初始化热键监听（已移除 keyboard 依赖，此方法保留为空）"""
        pass
    
    def _check_pause(self):
        """检查暂停状态，如果暂停则等待恢复"""
        if not self.pause_event.is_set():
            # 已暂停，等待恢复
            self.pause_event.wait()
    
    def _sleep_with_pause(self, seconds: float):
        """
        可中断的 sleep，如果暂停则等待恢复
        
        Args:
            seconds: 要等待的秒数
        """
        elapsed = 0.0
        check_interval = 0.1  # 每 0.1 秒检查一次暂停状态
        
        while elapsed < seconds:
            # 检查是否暂停
            if not self.pause_event.is_set():
                # 已暂停，等待恢复
                self.pause_event.wait()
            
            # 计算剩余时间
            remaining = seconds - elapsed
            sleep_time = min(check_interval, remaining)
            time.sleep(sleep_time)
            elapsed += sleep_time
    
    def _smart_wait_for_page_refresh(self, timeout=2):
        """
        智能等待页面刷新：最多等待指定时间，如果页面已加载则立即继续
        
        Args:
            timeout: 最大等待时间（秒），默认2秒
        """
        try:
            # 等待页面加载完成（document.readyState 为 complete）
            WebDriverWait(self.driver, timeout).until(
                lambda driver: driver.execute_script("return document.readyState") == "complete"
            )
        except TimeoutException:
            pass  # 超时也继续，不阻塞
    
    def _smart_wait_for_elements(self, by, value, timeout=2, min_count=1):
        """
        智能等待元素出现：最多等待指定时间，如果元素提前出现则立即返回
        
        Args:
            by: By 选择器类型
            value: 选择器值
            timeout: 最大等待时间（秒），默认2秒
            min_count: 最少需要找到的元素数量
        
        Returns:
            bool: 是否找到足够的元素
        """
        try:
            def elements_present(driver):
                elements = driver.find_elements(by, value)
                return len(elements) >= min_count
            
            WebDriverWait(self.driver, timeout).until(elements_present)
            return True
        except TimeoutException:
            return False
    
    def _wait_for_continue(self, message: str = "等待继续..."):
        """等待用户继续（通过 GUI 按钮或 Enter 键）"""
        if hasattr(self, 'gui_continue_event') and self.gui_continue_event is not None:
            # GUI 模式：先检查是否暂停
            if not self.pause_event.is_set():
                # 程序已暂停，等待恢复（通过 pause_event）
                print(f"\n⏸️  程序已暂停")
                print("⚠️  请在 GUI 界面点击「继续」按钮继续...")
                self.pause_event.wait()
                print("✅ 程序已继续")
            else:
                # 正常等待用户操作（通过 gui_continue_event）
                print(f"\n{message}")
                print("⚠️  请在 GUI 界面点击「继续」按钮...")
                # 通知 GUI 更新按钮状态为「继续」
                if self.gui_callback:
                    try:
                        self.gui_callback('set_waiting_state', True)
                    except:
                        pass
                self.gui_continue_event.clear()  # 重置事件
                self.gui_continue_event.wait()  # 等待 GUI 按钮点击
                # 恢复按钮状态为「暂停」
                if self.gui_callback:
                    try:
                        self.gui_callback('set_waiting_state', False)
                    except:
                        pass
                print("✅ 用户已点击继续")
        else:
            # 非 GUI 模式：检查是否暂停，如果暂停则等待恢复
            if not self.pause_event.is_set():
                # 程序已暂停，等待恢复
                print(f"\n⏸️  程序已暂停")
                print("⚠️  请在 GUI 界面点击「继续」按钮继续...")
                self.pause_event.wait()
                print("✅ 程序已继续")
            else:
                # 正常等待用户输入
                print(f"\n{message}")
                input("按 Enter 继续...")
    
    def _wait_for_element(self, by, value, timeout=10, clickable=False, visible=False):
        """
        智能等待元素出现
        
        Args:
            by: By 选择器类型
            value: 选择器值
            timeout: 超时时间（秒）
            clickable: 是否等待元素可点击
            visible: 是否等待元素可见
        
        Returns:
            元素对象或 None
        """
        try:
            if clickable:
                return WebDriverWait(self.driver, timeout).until(
                    EC.element_to_be_clickable((by, value))
                )
            elif visible:
                return WebDriverWait(self.driver, timeout).until(
                    EC.visibility_of_element_located((by, value))
                )
            else:
                return WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_element_located((by, value))
                )
        except TimeoutException:
            return None
    
    def _wait_for_elements(self, by, value, timeout=10, min_count=1):
        """
        等待多个元素出现
        
        Args:
            by: By 选择器类型
            value: 选择器值
            timeout: 超时时间（秒）
            min_count: 最少需要找到的元素数量
        
        Returns:
            元素列表或 None
        """
        try:
            def elements_present(driver):
                elements = driver.find_elements(by, value)
                return elements if len(elements) >= min_count else None
            
            return WebDriverWait(self.driver, timeout).until(elements_present)
        except TimeoutException:
            return None
    
    def _wait_for_page_ready(self, timeout=10):
        """
        等待页面加载完成
        
        Args:
            timeout: 超时时间（秒）
        
        Returns:
            bool: 是否加载完成
        """
        try:
            WebDriverWait(self.driver, timeout).until(
                lambda driver: driver.execute_script("return document.readyState") == "complete"
            )
            return True
        except TimeoutException:
            return False
    
    def _wait_for_page_change(self, current_url, timeout=10, alternative_selector=None):
        """
        等待页面 URL 改变或特定元素出现（用于点击后等待跳转）
        
        Args:
            current_url: 当前 URL
            timeout: 超时时间（秒）
            alternative_selector: 替代选择器元组 (By, value)，如果 URL 不变但元素出现也算成功
        
        Returns:
            bool: 是否成功跳转或元素出现
        """
        try:
            def page_changed(driver):
                if driver.current_url != current_url:
                    return True
                if alternative_selector:
                    by, value = alternative_selector
                    elements = driver.find_elements(by, value)
                    if len(elements) > 0:
                        return True
                return False
            
            WebDriverWait(self.driver, timeout).until(page_changed)
            return True
        except TimeoutException:
            return False
    
    def _contains_negative_keyword(self, text: str) -> bool:
        """
        檢查給定文字中是否包含任一負面關鍵字。
        
        例如：
            self.negative_text = "身障, 優先, VIP"
        則只要文字中包含「身障」或「優先」或「VIP」任一項，就會回傳 True。
        """
        if not self.negative_keywords:
            return False
        if not text:
            return False
        return any(kw in text for kw in self.negative_keywords)
    
    def _check_chrome_versions(self, chromedriver_path: Path, chrome_binary: Optional[str] = None) -> Tuple[Optional[str], Optional[str]]:
        """
        检查 Chrome 和 ChromeDriver 版本
        
        Returns:
            Tuple[chrome_version, chromedriver_version] 或 (None, None) 如果检查失败
        """
        chrome_version = None
        chromedriver_version = None
        
        # 检查 Chrome 版本
        if chrome_binary:
            try:
                result = subprocess.run(
                    [chrome_binary, '--version'],
                    capture_output=True,
                    text=True,
                    timeout=5
                )
                if result.returncode == 0:
                    # 提取版本号（例如：Google Chrome 143.0.7499.41）
                    match = re.search(r'(\d+)\.(\d+)\.(\d+)\.(\d+)', result.stdout)
                    if match:
                        chrome_version = match.group(0)
            except Exception as e:
                print(f"⚠️ 无法检查 Chrome 版本: {str(e)}")
        
        # 检查 ChromeDriver 版本
        try:
            result = subprocess.run(
                [str(chromedriver_path), '--version'],
                capture_output=True,
                text=True,
                timeout=5
            )
            if result.returncode == 0:
                # 提取版本号（例如：ChromeDriver 142.0.7444.59）
                match = re.search(r'(\d+)\.(\d+)\.(\d+)\.(\d+)', result.stdout)
                if match:
                    chromedriver_version = match.group(0)
        except Exception as e:
            print(f"⚠️ 无法检查 ChromeDriver 版本: {str(e)}")
        
        return chrome_version, chromedriver_version
    
    def _init_chrome_driver(self, script_dir: Path):
        """初始化 Chrome WebDriver"""
        chromedriver_path = script_dir / "webdriver" / "chromedriver"
        
        if not chromedriver_path.exists():
            raise FileNotFoundError(f"找不到 chromedriver: {chromedriver_path}")
        
        # 检查 ChromeDriver 执行权限
        if not os.access(chromedriver_path, os.X_OK):
            print(f"⚠️ ChromeDriver 没有执行权限，尝试添加执行权限...")
            os.chmod(chromedriver_path, 0o755)
        
        # 查找 Chrome 浏览器路径（macOS）
        chrome_binary_paths = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/usr/bin/google-chrome",
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser"
        ]
        
        chrome_binary = None
        for path in chrome_binary_paths:
            if os.path.exists(path):
                chrome_binary = path
                break
        
        # 检查版本兼容性
        chrome_version, chromedriver_version = self._check_chrome_versions(chromedriver_path, chrome_binary)
        if chrome_version and chromedriver_version:
            # 提取主版本号（第一个数字）
            chrome_major = int(chrome_version.split('.')[0])
            chromedriver_major = int(chromedriver_version.split('.')[0])
            
            if chrome_major != chromedriver_major:
                print(f"⚠️ 版本不匹配警告:")
                print(f"   Chrome 版本: {chrome_version} (主版本: {chrome_major})")
                print(f"   ChromeDriver 版本: {chromedriver_version} (主版本: {chromedriver_major})")
                print(f"   主版本号不匹配可能导致启动失败！")
                print(f"\n💡 解决方案:")
                print(f"   1. 访问 https://googlechromelabs.github.io/chrome-for-testing/")
                print(f"   2. 下载与 Chrome {chrome_major} 匹配的 ChromeDriver")
                print(f"   3. 替换 webdriver/chromedriver 文件")
                print(f"   4. 或者使用: pip install webdriver-manager")
                print(f"\n⚠️ 继续尝试启动，但可能会失败...\n")
        
        # 配置 Chrome 选项
        options = ChromeOptions()
        
        # 如果找到 Chrome 二进制路径，设置它
        if chrome_binary:
            options.binary_location = chrome_binary
            print(f"✅ 找到 Chrome 浏览器: {chrome_binary}")
        
        if self.headless:
            options.add_argument('--headless')
            options.add_argument('--headless=new')  # 使用新的 headless 模式
        
        # 添加更多稳定性参数
        options.add_argument('--no-sandbox')
        options.add_argument('--disable-dev-shm-usage')
        options.add_argument('--disable-gpu')
        options.add_argument('--disable-software-rasterizer')
        options.add_argument('--disable-extensions')
        options.add_argument('--disable-background-timer-throttling')
        options.add_argument('--disable-backgrounding-occluded-windows')
        options.add_argument('--disable-renderer-backgrounding')
        options.add_argument('--disable-features=TranslateUI')
        options.add_argument('--disable-ipc-flooding-protection')
        options.add_argument('--disable-blink-features=AutomationControlled')
        options.add_argument('--remote-debugging-port=9222')  # 添加远程调试端口，避免冲突
        
        # 设置窗口大小（避免某些布局问题）
        options.add_argument('--window-size=1920,1080')
        
        options.add_experimental_option("excludeSwitches", ["enable-automation", "enable-logging"])
        options.add_experimental_option('useAutomationExtension', False)
        
        # 設定 user-data-dir 以保存登入狀態
        # 使用 ~/selenium_data 作為用戶數據目錄
        user_data_dir = os.path.expanduser("~/selenium_data")
        # 确保目录存在
        os.makedirs(user_data_dir, exist_ok=True)
        # 检查目录权限
        if not os.access(user_data_dir, os.W_OK):
            print(f"⚠️ 用户数据目录没有写权限: {user_data_dir}")
        options.add_argument(f"--user-data-dir={user_data_dir}")
        
        # 创建 WebDriver (Selenium 4.x 使用 Service)
        # 添加重试机制，处理 Chrome 实例冲突
        max_retries = 3
        retry_count = 0
        last_error = None
        
        while retry_count < max_retries:
            try:
                # 每次重试时创建新的 options，使用不同的调试端口
                if retry_count > 0:
                    # 重新创建 options，使用不同的端口
                    options = ChromeOptions()
                    if chrome_binary:
                        options.binary_location = chrome_binary
                    if self.headless:
                        options.add_argument('--headless')
                        options.add_argument('--headless=new')
                    options.add_argument('--no-sandbox')
                    options.add_argument('--disable-dev-shm-usage')
                    options.add_argument('--disable-gpu')
                    options.add_argument('--disable-software-rasterizer')
                    options.add_argument('--disable-extensions')
                    options.add_argument('--disable-background-timer-throttling')
                    options.add_argument('--disable-backgrounding-occluded-windows')
                    options.add_argument('--disable-renderer-backgrounding')
                    options.add_argument('--disable-features=TranslateUI')
                    options.add_argument('--disable-ipc-flooding-protection')
                    options.add_argument('--disable-blink-features=AutomationControlled')
                    options.add_argument(f'--remote-debugging-port={9222 + retry_count}')
                    options.add_argument('--window-size=1920,1080')
                    options.add_experimental_option("excludeSwitches", ["enable-automation", "enable-logging"])
                    options.add_experimental_option('useAutomationExtension', False)
                    options.add_argument(f"--user-data-dir={user_data_dir}")
                
                # 创建 Service，添加日志级别控制
                service = ChromeService(
                    executable_path=str(chromedriver_path),
                    service_args=['--log-level=INFO']  # 减少日志输出
                )
                
                self.driver = webdriver.Chrome(service=service, options=options)
                print(f"✅ 使用 Chrome 浏览器（用户数据目录: {user_data_dir}）")
                break
            except Exception as e:
                retry_count += 1
                last_error = e
                error_msg = str(e)
                
                if "session not created" in error_msg.lower() or "chrome instance exited" in error_msg.lower():
                    if retry_count < max_retries:
                        print(f"⚠️ Chrome 启动失败（尝试 {retry_count}/{max_retries}）: {error_msg}")
                        print("⚠️ 可能是 Chrome 实例冲突或版本不匹配，尝试使用不同的端口...")
                        
                        # 尝试清理可能的僵尸进程
                        if retry_count == 1:
                            print("💡 提示：如果问题持续，请尝试：")
                            print("   1. 关闭所有 Chrome 浏览器窗口")
                            print("   2. 检查 ChromeDriver 版本是否与 Chrome 浏览器版本匹配")
                            print("   3. 运行: killall -9 chromedriver 2>/dev/null || true")
                        
                        self._sleep_with_pause(1)  # 错误重试时最多等待1秒
                        continue
                    else:
                        print(f"❌ Chrome 启动失败，已重试 {max_retries} 次")
                        print(f"   最后错误: {error_msg}")
                        print("\n💡 故障排除建议：")
                        print("   1. 关闭所有 Chrome 浏览器窗口和进程")
                        print("   2. 检查 ChromeDriver 版本是否与 Chrome 浏览器版本匹配")
                        print("      - Chrome 版本: 在浏览器中输入 chrome://version/")
                        print("      - ChromeDriver 版本: 运行 ./webdriver/chromedriver --version")
                        print("   3. 尝试更新 ChromeDriver 到最新版本")
                        print("   4. 运行: killall -9 chromedriver 2>/dev/null || true")
                        print("   5. 如果使用 macOS，确保 ChromeDriver 没有被 Gatekeeper 阻止")
                        if chrome_binary:
                            print(f"   6. Chrome 路径: {chrome_binary}")
                        raise Exception(f"Chrome 启动失败: {error_msg}\n\n请参考上述故障排除建议。")
                else:
                    # 其他错误直接抛出
                    raise
        
        if retry_count >= max_retries and last_error:
            raise last_error
    
    def _init_firefox_driver(self, script_dir: Path):
        """初始化 Firefox WebDriver"""
        geckodriver_path = script_dir / "webdriver" / "geckodriver"
        
        if not geckodriver_path.exists():
            raise FileNotFoundError(f"找不到 geckodriver: {geckodriver_path}")
        
        # 配置 Firefox 选项
        options = FirefoxOptions()
        if self.headless:
            options.add_argument('--headless')
        options.set_preference("dom.webdriver.enabled", False)
        options.set_preference('useAutomationExtension', False)
        
        # 設定 Firefox profile 以保存登入狀態
        # 使用 ~/selenium_firefox_profile 作為 Firefox profile 目錄
        firefox_profile_dir = os.path.expanduser("~/selenium_firefox_profile")
        # 確保目錄存在
        os.makedirs(firefox_profile_dir, exist_ok=True)
        # Firefox 使用 profile 參數
        options.add_argument(f"-profile")
        options.add_argument(firefox_profile_dir)
        
        # 创建 WebDriver (Selenium 4.x 使用 Service)
        service = FirefoxService(executable_path=str(geckodriver_path))
        self.driver = webdriver.Firefox(service=service, options=options)
        print(f"✅ 使用 Firefox 浏览器（Profile 目录: {firefox_profile_dir}）")
        
    def __del__(self):
        """清理资源（不自动关闭浏览器，让用户可以手动处理）"""
        # 注释掉自动关闭，让用户手动处理
        # if self.driver:
        #     self.driver.quit()
        pass
        
    def run(self) -> bool:
        """
        运行抢票流程
        
        Returns:
            bool: 是否成功完成所有步骤
        """
        # 步骤0: 打开网站并等待登录（如果 restart_from_step1 为 True，则跳过）
        if not self.restart_from_step1:
            print("\n=== 步骤0: 打开网站并等待登录 ===")
            print(f"正在打开网站: {self.base_url}")
            self.driver.get(self.base_url)
            
            # 等待页面加载完成
            if self._wait_for_page_ready(timeout=10):
                print("✅ 页面加载完成")
            else:
                print("⚠️ 页面加载超时，继续执行...")
            
            print("\n✅ 网站已打开")
            print("⚠️  请在浏览器中完成登录")
            self._wait_for_continue("登录完成后继续抢票流程...")
        else:
            # 从步骤1开始，重置标志
            print("\n=== 从头开始：跳过步骤0，从步骤1开始 ===")
            self.restart_from_step1 = False
        
        max_retries = 10  # 最大重试次数
        retry_count = 0
        
        while retry_count < max_retries:
            try:
                # 检查是否暂停
                self._check_pause()
                
                print(f"\n=== 开始抢票流程 (尝试 {retry_count + 1}/{max_retries}) ===")
                print(f"目标网址: {self.base_url}")
                print(f"目标日期: {self.target_date}")
                
                # 步骤1: 找到立即购票按钮（页面已在步骤0打开）
                self._check_pause()
                if not self.step1_find_buy_ticket_button():
                    print("❌ 步骤1失败: 找不到立即购票按钮")
                    retry_count += 1
                    continue
                
                # 步骤2: 点击立即购票按钮并获取场次列表
                self._check_pause()
                if not self.step2_click_buy_ticket_and_get_list():
                    print("❌ 步骤2失败: 无法获取场次列表")
                    retry_count += 1
                    continue
                
                # 步骤3: 找到匹配日期的立即订购按钮并点击
                self._check_pause()
                if not self.step3_find_and_click_target_date():
                    print("❌ 步骤3失败: 找不到目标日期的立即订购按钮")
                    retry_count += 1
                    continue
                
                # 步骤4: 选择区域并点击有空位的位置
                self._check_pause()
                if not self.step4_select_area():
                    print("❌ 步骤4失败: 无法选择区域或找不到有空位的位置")
                    retry_count += 1
                    continue
                
                # 步骤5: 选择票数、输入验证码、勾选同意并提交
                self._check_pause()
                if not self.step5_select_ticket_count_and_submit():
                    print("❌ 步骤5失败: 无法完成购票表单提交")
                    retry_count += 1
                    continue
                
                self._wait_for_continue("完成支付信息输入后继续...")
                print("✅ 所有步骤成功完成！")
                return True
                
            except Exception as e:
                print(f"\n❌ 发生错误: {str(e)}")
                import traceback
                traceback.print_exc()
                print("\n" + "="*50)
                print("⚠️  发生错误，浏览器将保持打开状态")
                print("    您可以手动检查并处理问题")
                print("    处理完成后，可以继续运行程序或手动操作")
                print("="*50)
                self._wait_for_continue("继续（或手动关闭程序）...")
                retry_count += 1
                # 短暂等待后重试（可中断）
                self._sleep_with_pause(0.5)
            finally:
                # 如果失败，重新访问初始页面（但不关闭浏览器）
                if retry_count < max_retries:
                    try:
                        self.driver.get(self.base_url)
                        # 等待页面加载
                        self._wait_for_page_ready(timeout=5)
                    except:
                        pass
        
        print(f"\n❌ 达到最大重试次数 ({max_retries})，抢票失败")
        print("⚠️  浏览器将保持打开状态，您可以手动继续操作")
        print("    如需关闭浏览器，请手动关闭或调用 bot.close()")
        return False
    
    def close(self):
        """关闭浏览器"""
        if self.driver:
            self.driver.quit()
            self.driver = None
    
    def step1_find_buy_ticket_button(self) -> bool:
        """
        步骤1: 找到「立即购票」按钮并点击
        
        Returns:
            bool: 是否成功找到并点击按钮
        """
        max_refresh_attempts = 3  # 最多刷新3次
        refresh_count = 0
        
        while refresh_count <= max_refresh_attempts:
            try:
                # 检查暂停
                self._check_pause()
                
                print(f"\n[步骤1] 查找立即购票按钮... (刷新次数: {refresh_count}/{max_refresh_attempts})")
                # 页面已在步骤0打开，这里不需要再次访问
                
                # 等待页面加载完成
                WebDriverWait(self.driver, 10).until(
                    EC.presence_of_element_located((By.TAG_NAME, "body"))
                )
                
                # 查找包含「立即购票」或「Buy Tickets」文字的链接
                # 使用较短的超时时间（2-3秒），如果找不到就刷新
                try:
                    # 使用 XPath 的 or 操作符同时匹配中文和英文
                    # 语法：查找包含「立即購票」或「Buy Tickets」文本的 div，其父元素是 a 标签
                    xpath = "//a[.//div[contains(text(), '立即購票')] or .//div[contains(text(), 'Buy Tickets')]]"
                    buy_ticket_button = WebDriverWait(self.driver, 3).until(
                        EC.element_to_be_clickable((By.XPATH, xpath))
                    )
                    
                    # 获取链接地址（用于调试日志）
                    buy_ticket_url = buy_ticket_button.get_attribute('href')
                    print(f"✅ 找到立即购票按钮: {buy_ticket_url}")
                    
                    # 处理相对路径（僅用於輸出日誌，實際點擊仍用元素本身）
                    if buy_ticket_url and buy_ticket_url.startswith('/'):
                        from urllib.parse import urljoin
                        buy_ticket_url = urljoin(self.base_url, buy_ticket_url)
                    
                    # 更穩定的點擊邏輯：處理元素變動、被遮擋等情況
                    try:
                        # 再次定位元素，避免 StaleElementReference
                        buy_ticket_button = self.driver.find_element(By.XPATH, xpath)
                        # 滾動到可視範圍中間
                        self.driver.execute_script(
                            "arguments[0].scrollIntoView({block: 'center', inline: 'center'});",
                            buy_ticket_button,
                        )
                        # 優先用 JavaScript 點擊，避免被遮擋 / 動畫影響
                        self.driver.execute_script("arguments[0].click();", buy_ticket_button)
                        print("✅ 已通过 JavaScript 点击立即购票按钮")
                    except (StaleElementReferenceException, ElementClickInterceptedException, ElementNotInteractableException) as click_err:
                        print(f"⚠️ JavaScript 点击立即购票按钮失败，尝试使用 WebDriver.click(): {click_err}")
                        try:
                            # 再重找一次元素再點
                            buy_ticket_button = self.driver.find_element(By.XPATH, xpath)
                            buy_ticket_button.click()
                            print("✅ 已通过 WebDriver.click() 点击立即购票按钮")
                        except Exception as final_err:
                            print(f"❌ 立即购票按钮点击失败: {final_err}")
                            return False
                    
                    # 智能等待页面响应：最多等待3秒，如果列表容器或页面跳转提前出现则立即继续
                    print("⏳ 等待页面加载（最多等待3秒，如果元素提前出现则立即继续）...")
                    try:
                        def list_or_redirect_appeared(driver):
                            # 检查列表容器是否出现
                            if len(driver.find_elements(By.ID, "gameListContainer")) > 0:
                                return True
                            if len(driver.find_elements(By.ID, "gameList")) > 0:
                                return True
                            # 检查是否跳转到游戏页面
                            if "/activity/game/" in driver.current_url:
                                return True
                            return False
                        
                        # 最多等待3秒，如果元素提前出现则立即继续
                        WebDriverWait(self.driver, 3).until(list_or_redirect_appeared)
                        print("✅ 列表容器已出现")
                    except TimeoutException:
                        print("⚠️ 3秒内未检测到列表容器，但继续执行...")
                        # 可能已经跳转到其他页面，继续执行
                    
                    return True
                    
                except TimeoutException:
                    print(f"⚠️ 等待2-3秒后仍未找到立即购票按钮")
                    if refresh_count < max_refresh_attempts:
                        print("⚠️ 刷新页面重试...")
                        self.driver.refresh()
                        refresh_count += 1
                        self._smart_wait_for_page_refresh(timeout=2)  # 智能等待页面刷新，最多2秒
                        continue
                    else:
                        print("❌ 刷新次数已达上限，找不到立即购票按钮")
                        return False
                
            except Exception as e:
                print(f"❌ 步骤1异常: {str(e)}")
                if refresh_count < max_refresh_attempts:
                    print("⚠️ 刷新页面重试...")
                    self.driver.refresh()
                    refresh_count += 1
                    self._sleep_with_pause(1)  # 错误重试时最多等待1秒
                    continue
                return False
        
        return False
    
    def step2_click_buy_ticket_and_get_list(self) -> bool:
        """
        步骤2: 等待场次列表展开
        
        Returns:
            bool: 是否成功获取场次列表
        """
        try:
            print("\n[步骤2] 等待场次列表展开...")
            
            # 等待 gameListContainer 或 gameList 出现
            # 先尝试等待 gameListContainer
            try:
                WebDriverWait(self.driver, 10).until(
                    EC.presence_of_element_located((By.ID, "gameListContainer"))
                )
                print("✅ 找到 gameListContainer")
            except TimeoutException:
                pass
            
            # 等待 gameList 出现
            try:
                game_list = WebDriverWait(self.driver, 10).until(
                    EC.presence_of_element_located((By.ID, "gameList"))
                )
                print("✅ 场次列表已展开")
                
                # 智能等待至少有一个场次行出现
                def wait_for_rows(driver):
                    rows = game_list.find_elements(By.CSS_SELECTOR, "tr.gridc")
                    if len(rows) > 0:
                        return rows
                    return None
                
                try:
                    rows = WebDriverWait(self.driver, 10).until(wait_for_rows)
                    print(f"✅ 找到 {len(rows)} 个场次")
                    
                    # 额外等待，确保「Find tickets」按钮完全加载（可能需要2-3秒）
                    print("⏳ 等待「Find tickets」按钮完全加载...")
                    
                    return True
                except TimeoutException:
                    print("❌ 列表展开但找不到场次数据")
                    return False
                    
            except TimeoutException:
                print("❌ 找不到 gameList，列表可能未展开")
                return False
            
        except Exception as e:
            print(f"❌ 步骤2异常: {str(e)}")
            return False
    
    def step3_find_and_click_target_date(self) -> bool:
        """
        步骤3: 找到匹配日期或名称的立即订购按钮并点击
        
        Returns:
            bool: 是否成功找到并点击目标场次的按钮
        """
        max_retries = 3  # 最多重试3次
        retry_count = 0
        
        while retry_count < max_retries:
            try:
                print(f"\n[步骤3] 查找目标日期的立即订购按钮 (尝试 {retry_count + 1}/{max_retries})...")
                
                # 获取所有场次行
                rows = self.driver.find_elements(By.CSS_SELECTOR, "tr.gridc")
                
                if len(rows) == 0:
                    print("❌ 找不到场次列表")
                    if retry_count < max_retries - 1:
                        print("⚠️ 重新点击「立即購票」按钮...")
                        if not self._retry_click_buy_ticket():
                            retry_count += 1
                            continue
                    return False
                
                target_button = None
                matched_info = None
                found_match_but_no_button = False

                # 先收集所有可用的「Find tickets / 立即訂購」链接，保存起来供调试或后续使用
                self.find_tickets_links = []
                for row in rows:
                    try:
                        time_cell = row.find_element(By.CSS_SELECTOR, "td:nth-child(1)")
                        name_cell = row.find_element(By.CSS_SELECTOR, "td:nth-child(2)")
                        time_text = time_cell.text.strip()
                        name_text = name_cell.text.strip()

                        button_cell = row.find_element(By.CSS_SELECTOR, "td:last-child")
                        button_text = button_cell.text.strip()

                        # 跳过「選購一空」或「No tickets available」的场次
                        if "選購一空" in button_text or "No tickets available" in button_text:
                            continue

                        try:
                            # 查找包含「立即訂購」或「Find tickets」的按钮
                            btn = button_cell.find_element(
                                By.XPATH,
                                ".//button[contains(text(), '立即訂購') or contains(text(), 'Find tickets')]"
                            )
                        except NoSuchElementException:
                            # 如果找不到，尝试查找任何 btn-primary 按钮
                            try:
                                btn = button_cell.find_element(By.CSS_SELECTOR, "button.btn-primary")
                            except NoSuchElementException:
                                continue

                        order_url = btn.get_attribute("data-href")
                        if order_url:
                            self.find_tickets_links.append(
                                {"time": time_text, "name": name_text, "url": order_url}
                            )
                    except Exception:
                        # 收集链接时的任何异常都忽略，不影响正常流程
                        continue
                
                # 如果不特定场次，直接选择第一个可用的
                if not self.specific_game:
                    print("✅ 不特定场次模式，选择第一个可用的场次...")
                    for row in rows:
                        try:
                            # 获取场次信息（第一列：时间，第二列：名称）
                            time_cell = row.find_element(By.CSS_SELECTOR, "td:nth-child(1)")
                            name_cell = row.find_element(By.CSS_SELECTOR, "td:nth-child(2)")
                            time_text = time_cell.text.strip()
                            name_text = name_cell.text.strip()
                            print(f"  检查场次: {time_text} - {name_text}")
                            
                            # 尝试找到立即订购按钮（支持中文和英文）
                            try:
                                # 查找按钮（支持「立即訂購」和「Find tickets」）
                                button_cell = row.find_element(By.CSS_SELECTOR, "td:last-child")
                                # 检查按钮文本
                                button_text = button_cell.text.strip()
                                
                                # 检查是否显示「選購一空」或「No tickets available」
                                if "選購一空" in button_text or "No tickets available" in button_text:
                                    print(f"  ⚠️ 场次显示无票: {button_text}，尝试下一个...")
                                    continue
                                
                                # 查找按钮元素（支持中文和英文文本）
                                try:
                                    # 尝试查找包含「立即訂購」或「Find tickets」的按钮
                                    target_button = button_cell.find_element(By.XPATH, 
                                        ".//button[contains(text(), '立即訂購') or contains(text(), 'Find tickets')]")
                                except NoSuchElementException:
                                    # 如果找不到，尝试查找任何 btn-primary 按钮
                                    target_button = button_cell.find_element(By.CSS_SELECTOR, "button.btn-primary")
                                
                                matched_info = f"{time_text} - {name_text}"
                                print(f"✅ 找到可用场次: {matched_info}")
                                break
                            except NoSuchElementException:
                                print(f"  ⚠️ 场次无可用按钮，尝试下一个...")
                                continue
                        except Exception as e:
                            print(f"  ⚠️ 解析场次失败: {str(e)}")
                            continue
                else:
                    # 特定场次模式：按日期或名称匹配
                    for row in rows:
                        try:
                            # 获取第一列（演出时间）
                            time_cell = row.find_element(By.CSS_SELECTOR, "td:nth-child(1)")
                            time_text = time_cell.text.strip()
                            
                            # 获取第二列（场次名称）
                            name_cell = row.find_element(By.CSS_SELECTOR, "td:nth-child(2)")
                            name_text = name_cell.text.strip()
                            
                            # 检查是否匹配目标日期或名称
                            match_date = False
                            match_name = False
                            
                            # 检查日期匹配（target_date 可能是字符串或列表）
                            if isinstance(self.target_date, list):
                                # 多个日期：检查任一日期匹配
                                match_date = any(date in time_text or time_text in date for date in self.target_date if date)
                            elif self.target_date:
                                # 单个日期
                                match_date = self.target_date in time_text or time_text in self.target_date
                            
                            # 检查名称匹配
                            if self.target_game_name:
                                match_name = self.target_game_name in name_text or name_text in self.target_game_name
                            
                            # 如果日期或名称任一匹配，就选择该场次
                            if match_date or match_name:
                                matched_info = f"{time_text} - {name_text}"
                                if match_date:
                                    print(f"✅ 找到匹配日期的场次: {matched_info}")
                                if match_name:
                                    print(f"✅ 找到匹配名称的场次: {matched_info}")
                                
                                # 在同一行中找到立即订购按钮（支持中文和英文）
                                try:
                                    button_cell = row.find_element(By.CSS_SELECTOR, "td:last-child")
                                    button_text = button_cell.text.strip()
                                    
                                    # 检查是否显示「選購一空」或「No tickets available」
                                    if "選購一空" in button_text or "No tickets available" in button_text:
                                        print(f"⚠️ 匹配的场次显示无票: {button_text}")
                                        found_match_but_no_button = True
                                        break  # 跳出循环，准备重试
                                    
                                    # 查找按钮元素（支持中文和英文文本）
                                    try:
                                        # 尝试查找包含「立即訂購」或「Find tickets」的按钮
                                        target_button = button_cell.find_element(By.XPATH, 
                                            ".//button[contains(text(), '立即訂購') or contains(text(), 'Find tickets')]")
                                    except NoSuchElementException:
                                        # 如果找不到，尝试查找任何 btn-primary 按钮
                                        target_button = button_cell.find_element(By.CSS_SELECTOR, "button.btn-primary")
                                    
                                    break
                                except NoSuchElementException:
                                    print("⚠️ 找到匹配场次但找不到按钮")
                                    found_match_but_no_button = True
                                    break  # 跳出循环，准备重试
                                
                        except NoSuchElementException:
                            continue
                
                # 如果找到匹配但找不到按钮或显示无票，重新点击「立即購票」或「Buy Tickets」按钮
                if found_match_but_no_button:
                    print("⚠️ 按钮可能还未显示或显示无票，重新点击「立即購票」或「Buy Tickets」按钮...")
                    if retry_count < max_retries - 1:
                        if self._retry_click_buy_ticket():
                            retry_count += 1
                            # 智能等待列表重新加载，最多2秒
                            self._smart_wait_for_elements(By.CSS_SELECTOR, "div.zone-label", timeout=2, min_count=1)
                            continue
                    else:
                        print("❌ 重试次数已达上限，无法找到按钮")
                        return False
                
                if not target_button:
                    if self.specific_game:
                        print(f"❌ 找不到匹配的场次")
                        if self.target_date:
                            print(f"  目标日期: {self.target_date}")
                        if self.target_game_name:
                            print(f"  目标名称: {self.target_game_name}")
                    else:
                        print("❌ 找不到任何可用的场次")
                    
                    # 打印所有可用的场次供调试
                    print("可用的场次:")
                    for row in rows:
                        try:
                            time_cell = row.find_element(By.CSS_SELECTOR, "td:nth-child(1)")
                            name_cell = row.find_element(By.CSS_SELECTOR, "td:nth-child(2)")
                            time_text = time_cell.text.strip()
                            name_text = name_cell.text.strip()
                            print(f"  - {time_text} | {name_text}")
                        except:
                            pass
                    return False
                
                # 获取按钮的 data-href 属性
                order_url = target_button.get_attribute('data-href')
                if not order_url:
                    print("❌ 按钮没有 data-href 属性")
                    if retry_count < max_retries - 1:
                        print("⚠️ 重新点击「立即購票」按钮...")
                        if self._retry_click_buy_ticket():
                            retry_count += 1
                            time.sleep(1)
                            continue
                    return False
                
                print(f"✅ 找到立即订购按钮: {order_url}")
                
                # 点击按钮
                print(f"\n[步骤3] 点击立即订购按钮，跳转到: {order_url}")
                
                # 记录当前 URL
                current_url = self.driver.current_url
                
                # 使用 JavaScript 点击，更可靠
                self.driver.execute_script("arguments[0].click();", target_button)
                
                # 等待页面跳转或区域列表出现（智能等待）
                self._wait_for_page_change(
                    current_url, 
                    timeout=10,
                    alternative_selector=(By.CSS_SELECTOR, "div.zone.area-list")
                )
                
                self.final_url = self.driver.current_url
                # 保存区域选择页面URL（步骤4的URL）
                self.area_selection_url = self.final_url
                print(f"✅ 成功跳转到订票页面: {self.final_url}")
                
                # 如果设置了GUI回调，通知GUI更新 step4_url 以及所有 Find tickets 链接
                if self.gui_callback:
                    try:
                        self.gui_callback('update_step4_url', self.area_selection_url)
                        print(f"✅ 已保存区域选择页面URL到GUI: {self.area_selection_url}")
                    except Exception as e:
                        print(f"⚠️ 更新GUI失败: {str(e)}")
                    
                    # 同时将所有可用的 Find tickets 連結同步給 GUI
                    try:
                        self.gui_callback('update_step4_links', self.find_tickets_links)
                        print(f"✅ 已將 {len(self.find_tickets_links)} 個 Find tickets 連結同步到 GUI")
                    except Exception as e:
                        print(f"⚠️ 同步 Find tickets 連結到 GUI 失敗: {str(e)}")
                
                return True
                
            except Exception as e:
                print(f"❌ 步骤3异常: {str(e)}")
                if retry_count < max_retries - 1:
                    print("⚠️ 重新点击「立即購票」按钮...")
                    if self._retry_click_buy_ticket():
                        retry_count += 1
                        time.sleep(1)
                        continue
                return False
        
        return False
    
    def _retry_click_buy_ticket(self) -> bool:
        """
        重新点击「立即購票」或「Buy Tickets」按钮
        
        Returns:
            bool: 是否成功点击
        """
        try:
            # 查找并点击「立即購票」或「Buy Tickets」按钮
            buy_ticket_button = WebDriverWait(self.driver, 10).until(
                EC.element_to_be_clickable((By.XPATH, "//a[.//div[contains(text(), '立即購票')] or .//div[contains(text(), 'Buy Tickets')]]"))
            )
            
            buy_ticket_button.click()
            print("✅ 已重新点击「立即購票」按钮")
            
            # 等待列表重新加载
            try:
                WebDriverWait(self.driver, 10).until(
                    EC.presence_of_element_located((By.ID, "gameList"))
                )
                print("✅ 场次列表已重新加载")
                return True
            except TimeoutException:
                print("⚠️ 等待列表加载超时")
                return False
                
        except Exception as e:
            print(f"❌ 重新点击「立即購票」按钮失败: {str(e)}")
            return False
    
    def step4_select_area(self) -> bool:
        """
        步骤4: 选择区域并点击有空位的位置
        
        Returns:
            bool: 是否成功选择区域并点击位置
        """
        max_refresh_attempts = 3  # 最多刷新3次
        refresh_count = 0
        
        while refresh_count <= max_refresh_attempts:
            try:
                print(f"\n[步骤4] 等待区域列表加载... (刷新次数: {refresh_count}/{max_refresh_attempts})")
                
                # 等待区域列表容器出现
                zone_container = self._wait_for_element(
                    By.CSS_SELECTOR, "div.zone.area-list", timeout=10
                )
                if not zone_container:
                    print("❌ 找不到区域列表容器")
                    if refresh_count < max_refresh_attempts:
                        print("⚠️ 刷新页面重试...")
                        self.driver.refresh()
                        refresh_count += 1
                        time.sleep(2)
                        continue
                    return False
                print("✅ 找到区域列表容器")
                
                # 等待区域标签出现（确保内容已加载）
                try:
                    WebDriverWait(self.driver, 5).until(
                        EC.presence_of_element_located((By.CSS_SELECTOR, "div.zone-label"))
                    )
                except TimeoutException:
                    pass  # 可能已经加载完成
                
                # 获取所有区域标签
                zone_labels = self.driver.find_elements(By.CSS_SELECTOR, "div.zone-label")
                
                # 判断是否选择所有区域（除了 negative text）
                select_all_areas = len(self.preferred_areas) == 0
                
                if select_all_areas:
                    print("\n[步骤4] 选择所有区域（排除负面文字）...")
                    # 遍历所有区域，排除包含 negative text 的区域
                    # 注意：不保存元素引用，只保存 data-id 和文本，避免 stale element
                    areas_to_check = []
                    # 使用索引遍历，如果遇到 stale element 可以重新获取
                    max_retries = 3
                    retry_count = 0
                    while retry_count < max_retries:
                        try:
                            # 重新获取元素，避免 stale element
                            zone_labels = self.driver.find_elements(By.CSS_SELECTOR, "div.zone-label")
                            if len(zone_labels) == 0:
                                if retry_count < max_retries - 1:
                                    retry_count += 1
                                    self._sleep_with_pause(0.5)
                                    continue
                                break
                            
                            # 遍历所有区域标签
                            for idx in range(len(zone_labels)):
                                try:
                                    # 每次迭代都重新获取，避免 stale element
                                    zone_labels = self.driver.find_elements(By.CSS_SELECTOR, "div.zone-label")
                                    if idx >= len(zone_labels):
                                        break
                                    zone_label = zone_labels[idx]
                                    
                                    # 立即获取 data-id 和文本，避免保存元素引用
                                    # 使用 JavaScript 获取属性，避免 stale element
                                    try:
                                        zone_data_id = self.driver.execute_script(
                                            "return arguments[0].getAttribute('data-id');", zone_label
                                        )
                                        zone_text = self.driver.execute_script(
                                            "var b = arguments[0].querySelector('b'); return b ? b.textContent : '';", zone_label
                                        )
                                    except (StaleElementReferenceException, Exception):
                                        # 如果元素失效，重新获取
                                        zone_labels = self.driver.find_elements(By.CSS_SELECTOR, "div.zone-label")
                                        if idx >= len(zone_labels):
                                            break
                                        zone_label = zone_labels[idx]
                                        try:
                                            zone_data_id = self.driver.execute_script(
                                                "return arguments[0].getAttribute('data-id');", zone_label
                                            )
                                            zone_text = self.driver.execute_script(
                                                "var b = arguments[0].querySelector('b'); return b ? b.textContent : '';", zone_label
                                            )
                                        except:
                                            continue
                                    
                                    # 檢查是否包含任一負面關鍵字
                                    if self._contains_negative_keyword(zone_text):
                                        print(f"  ⚠️ 跳过区域（包含负面文字: {self.negative_text}）: {zone_text}")
                                        continue
                                    # 提取价位数字
                                    numbers = re.findall(r'\d+', zone_text)
                                    if numbers:
                                        # 使用最后一个数字作为价位（通常是价位）
                                        area_num = int(numbers[-1])
                                        # 保存 data-id 而不是元素引用
                                        areas_to_check.append((area_num, zone_data_id, zone_text))
                                        print(f"  ✅ 找到区域: {zone_text} (价位: {area_num}, data-id: {zone_data_id})")
                                except (StaleElementReferenceException, Exception) as e:
                                    # 如果遇到 stale element，继续下一个
                                    continue
                            break  # 成功处理完所有元素，退出重试循环
                        except Exception as e:
                            retry_count += 1
                            if retry_count < max_retries:
                                time.sleep(0.5)
                                continue
                            print(f"  获取区域列表失败: {str(e)}")
                            break
                    
                    if len(areas_to_check) == 0:
                        print("⚠️ 没有找到符合条件的区域")
                        if refresh_count < max_refresh_attempts:
                            print("⚠️ 刷新页面重试...")
                            self.driver.refresh()
                            refresh_count += 1
                            time.sleep(2)
                            continue
                        return False
                    
                    # 按价位排序（从高到低）
                    areas_to_check.sort(key=lambda x: x[0], reverse=True)
                    print(f"\n✅ 找到 {len(areas_to_check)} 个符合条件的区域，按价位从高到低检查...")
                else:
                    # 按优先级遍历用户指定的区域
                    # 注意：不保存元素引用，只保存 data-id 和文本，避免 stale element
                    areas_to_check = []
                    for area_num in self.preferred_areas:
                        # 使用索引遍历，如果遇到 stale element 可以重新获取
                        max_retries = 3
                        retry_count = 0
                        while retry_count < max_retries:
                            try:
                                # 重新获取元素，避免 stale element
                                zone_labels = self.driver.find_elements(By.CSS_SELECTOR, "div.zone-label")
                                if len(zone_labels) == 0:
                                    if retry_count < max_retries - 1:
                                        retry_count += 1
                                        self._sleep_with_pause(0.5)
                                        continue
                                    break
                                
                                for idx in range(len(zone_labels)):
                                    try:
                                        # 每次迭代都重新获取，避免 stale element
                                        zone_labels = self.driver.find_elements(By.CSS_SELECTOR, "div.zone-label")
                                        if idx >= len(zone_labels):
                                            break
                                        zone_label = zone_labels[idx]
                                        
                                        # 立即获取 data-id 和文本，避免保存元素引用
                                        # 使用 JavaScript 获取属性，避免 stale element
                                        try:
                                            zone_data_id = self.driver.execute_script(
                                                "return arguments[0].getAttribute('data-id');", zone_label
                                            )
                                            zone_text = self.driver.execute_script(
                                                "var b = arguments[0].querySelector('b'); return b ? b.textContent : '';", zone_label
                                            )
                                        except (StaleElementReferenceException, Exception):
                                            # 如果元素失效，重新获取
                                            zone_labels = self.driver.find_elements(By.CSS_SELECTOR, "div.zone-label")
                                            if idx >= len(zone_labels):
                                                break
                                            zone_label = zone_labels[idx]
                                            try:
                                                zone_data_id = self.driver.execute_script(
                                                    "return arguments[0].getAttribute('data-id');", zone_label
                                                )
                                                zone_text = self.driver.execute_script(
                                                    "return arguments[0].querySelector('b')?.textContent || '';", zone_label
                                                )
                                            except:
                                                continue
                                        
                                        # 檢查是否包含任一負面關鍵字
                                        if self._contains_negative_keyword(zone_text):
                                            continue
                                        # 从文本中提取所有数字，寻找匹配的价位
                                        numbers = re.findall(r'\d+', zone_text)
                                        for num_str in numbers:
                                            zone_number = int(num_str)
                                            if zone_number == area_num:
                                                # 保存 data-id 而不是元素引用
                                                areas_to_check.append((area_num, zone_data_id, zone_text))
                                                break
                                    except (StaleElementReferenceException, Exception) as e:
                                        # 如果遇到 stale element，继续下一个
                                        continue
                                break  # 成功处理完所有元素，退出重试循环
                            except Exception as e:
                                retry_count += 1
                                if retry_count < max_retries:
                                    self._sleep_with_pause(0.5)
                                    continue
                                break
                
                # 遍历要检查的区域
                found_any_seat = False
                for area_num, zone_data_id, zone_text in areas_to_check:
                    print(f"\n[步骤4] 查找区域: {zone_text} (价位: {area_num})")
                    
                    if not zone_data_id:
                        print(f"⚠️ 区域没有 data-id 属性，尝试下一个区域...")
                        continue
                    
                    print(f"✅ 区域 data-id: {zone_data_id}")
                    
                    # 查找对应的区域列表（ul.area-list）
                    # 每次重新查找，避免 stale element
                    try:
                        area_list = self.driver.find_element(By.ID, zone_data_id)
                    except NoSuchElementException:
                        print(f"⚠️ 找不到区域列表 {zone_data_id}")
                        continue
                    
                    # 查找该区域下所有有空位的位置
                    available_seats = []
                    # 重新查找座位链接，避免 stale element
                    try:
                        seat_links = area_list.find_elements(By.CSS_SELECTOR, "li.select_form_b > a")
                    except StaleElementReferenceException:
                        # 如果 area_list 失效，重新查找
                        try:
                            area_list = self.driver.find_element(By.ID, zone_data_id)
                            seat_links = area_list.find_elements(By.CSS_SELECTOR, "li.select_form_b > a")
                        except Exception as e:
                            print(f"  ⚠️ 重新查找区域列表失败: {str(e)}")
                            continue
                    
                    for seat_link in seat_links:
                        try:
                            # 立即获取所有需要的信息，避免保存元素引用
                            link_text = seat_link.text.strip()
                            seat_id = seat_link.get_attribute('id')
                            
                            # 检查是否已售完（支持中文和英文）
                            if ("已售完" in link_text or "Sold out" in link_text or 
                                "sold out" in link_text.lower()):
                                # 跳过已售完的位置
                                print(f"⚠️ 偵測到售完位置: {link_text}")
                                continue
                            
                            # 如果不是已售完，则认为有空位
                            # 尝试提取剩余座位数（支持中文和英文格式）
                            remaining_seats = 0
                            # 英文格式: "X seat(s) remaining"
                            seat_match = re.search(r'(\d+)\s+seat\(s\)\s+remaining', link_text, re.IGNORECASE)
                            if seat_match:
                                remaining_seats = int(seat_match.group(1))
                            else:
                                # 中文格式: "剩餘 X" 或 "剩余 X"
                                chinese_match = re.search(r'剩[餘余]\s*(\d+)', link_text)
                                if chinese_match:
                                    remaining_seats = int(chinese_match.group(1))
                                else:
                                    # 如果提取不到具体数字，尝试查找其他可能的数字格式
                                    # 或者设置为 1（表示有空位但数量未知）
                                    remaining_seats = 1
                            
                            # 保存 seat_id 而不是元素引用，使用时重新查找
                            available_seats.append({
                                'seat_id': seat_id,
                                'remaining': remaining_seats,
                                'text': link_text,
                                'zone_data_id': zone_data_id
                            })
                            
                            if remaining_seats > 1:
                                print(f"  ✅ 找到有空位: {link_text} (剩余: {remaining_seats})")
                            else:
                                print(f"  ✅ 找到有空位: {link_text}")
                                
                        except (StaleElementReferenceException, Exception) as e:
                            print(f"  ⚠️ 处理位置时出错: {str(e)}")
                            continue
                    
                    if len(available_seats) == 0:
                        print(f"⚠️ 价位 {area_num} 的区域没有空位，尝试下一个区域...")
                        continue
                    
                    # 检查是否所有位置都显示「熱賣中」
                    all_hot_selling = all("熱賣中" in seat['text'] for seat in available_seats)
                    
                    if all_hot_selling:
                        # 如果所有位置都显示「熱賣中」，随机选择一个
                        import random
                        best_seat = random.choice(available_seats)
                        print(f"\n✅ 所有位置都显示「熱賣中」，随机选择位置: {best_seat['text']}")
                        print(f"   位置ID: {best_seat['seat_id']}")
                    else:
                        # 按剩余座位数排序，选择座位数最多的
                        available_seats.sort(key=lambda x: x['remaining'], reverse=True)
                        best_seat = available_seats[0]
                        print(f"\n✅ 选择剩余座位数最多的位置: {best_seat['text']}")
                        print(f"   剩余座位: {best_seat['remaining']}")
                        print(f"   位置ID: {best_seat['seat_id']}")
                    
                    # 点击选中的位置
                    # 重新查找元素，避免 stale element
                    try:
                        print(f"\n[步骤4] 点击位置: {best_seat['text']}")
                        # 重新查找座位元素
                        try:
                            area_list = self.driver.find_element(By.ID, best_seat['zone_data_id'])
                            seat_element = area_list.find_element(By.ID, best_seat['seat_id'])
                        except (StaleElementReferenceException, NoSuchElementException):
                            # 如果元素失效，重新查找
                            area_list = self.driver.find_element(By.ID, best_seat['zone_data_id'])
                            seat_element = area_list.find_element(By.ID, best_seat['seat_id'])
                        
                        current_url = self.driver.current_url
                        
                        # 使用 JavaScript 点击，更可靠
                        self.driver.execute_script("arguments[0].click();", seat_element)
                        
                        # 等待页面跳转或表单出现（智能等待）
                        self._wait_for_page_change(
                            current_url,
                            timeout=10,
                            alternative_selector=(By.CSS_SELECTOR, "select[name*='ticketPrice']")
                        )
                        
                        self.final_url = self.driver.current_url
                        print(f"✅ 成功点击位置，当前页面: {self.final_url}")
                        return True
                        
                    except Exception as e:
                        print(f"⚠️ 点击位置失败: {str(e)}，尝试下一个区域...")
                        continue
                    
                    # 如果找到位置并成功点击，标记为成功
                    found_any_seat = True
                    break  # 跳出区域循环
            
                # 如果找到位置，返回成功
                if found_any_seat:
                    return True
                
                # 所有优先区域都没有空位，尝试刷新页面
                if refresh_count < max_refresh_attempts:
                    print("\n⚠️ 所有优先区域都没有空位，刷新页面重试...")
                    self.driver.refresh()
                    refresh_count += 1
                    time.sleep(2)  # 等待页面刷新
                    continue
                else:
                    print("❌ 所有优先区域都没有空位（已尝试刷新）")
                    return False
                    
            except Exception as e:
                print(f"❌ 步骤4异常: {str(e)}")
                import traceback
                traceback.print_exc()
                if refresh_count < max_refresh_attempts:
                    print("⚠️ 刷新页面重试...")
                    self.driver.refresh()
                    refresh_count += 1
                    time.sleep(2)
                    continue
                return False
        
        return False
    
    def step5_select_ticket_count_and_submit(self) -> bool:
        """
        步骤5: 选择票数、输入验证码、勾选同意并提交
        
        Returns:
            bool: 是否成功提交表单
        """
        try:
            print("\n[步骤5] 填写购票表单...")
            
            # 等待票数选择下拉菜单出现（智能等待）
            ticket_select_element = self._wait_for_element(
                By.CSS_SELECTOR, "select[name*='ticketPrice']", timeout=10
            )
            if not ticket_select_element:
                print("⚠️ 票数选择菜单未出现，继续尝试...")
            
            # 1. 选择票数
            print(f"[步骤5-1] 选择票数: {self.ticket_count} 张")
            try:
                # 查找票数选择下拉菜单（可能有多个，选择第一个可用的）
                ticket_selects = self.driver.find_elements(By.CSS_SELECTOR, "select.form-select.mobile-select[name*='ticketPrice']")
                
                if len(ticket_selects) == 0:
                    # 尝试其他可能的选择器
                    ticket_selects = self.driver.find_elements(By.CSS_SELECTOR, "select[name*='ticketPrice']")
                
                if len(ticket_selects) == 0:
                    print("❌ 找不到票数选择下拉菜单")
                    return False
                
                # 选择第一个下拉菜单
                ticket_select = Select(ticket_selects[0])
                
                # 检查是否有足够的票数选项
                max_option = 0
                for option in ticket_select.options:
                    try:
                        value = int(option.get_attribute('value'))
                        if value > max_option:
                            max_option = value
                    except:
                        pass
                
                if self.ticket_count > max_option:
                    print(f"⚠️ 请求的票数 ({self.ticket_count}) 超过最大可选数量 ({max_option})，使用最大数量")
                    self.ticket_count = max_option
                
                # 选择票数
                ticket_select.select_by_value(str(self.ticket_count))
                print(f"✅ 已选择 {self.ticket_count} 张票")
                
                # 等待下拉菜单值改变（验证选择成功）
                try:
                    WebDriverWait(self.driver, 3).until(
                        lambda driver: ticket_select.first_selected_option.get_attribute('value') == str(self.ticket_count)
                    )
                except TimeoutException:
                    pass  # 可能已经选择成功
                
            except Exception as e:
                print(f"❌ 选择票数失败: {str(e)}")
                return False
            
            # 2. 处理验证码：优先尝试 OCR 自动识别，其次才是手动输入
            print("[步骤5-2] 处理验证码...")
            try:
                # 确保验证码输入框和图片存在
                captcha_input = WebDriverWait(self.driver, 10).until(
                    EC.presence_of_element_located((By.ID, "TicketForm_verifyCode"))
                )
                captcha_img = WebDriverWait(self.driver, 10).until(
                    EC.presence_of_element_located((By.ID, "TicketForm_verifyCode-image"))
                )
                print("✅ 验证码输入框与图片已就绪")
            except TimeoutException:
                print("❌ 找不到验证码输入框或图片")
                return False
            except Exception as e:
                print(f"❌ 初始化验证码处理失败: {str(e)}")
                return False

            # 是否启用 OCR 自动识别
            use_ocr = self.ocr is not None and (self.ocr_captcha_with_submit or self.ocr_captcha_force_submit)
            ocr_succeeded = False

            if use_ocr:
                print("🔍 检测到已启用 OCR 自动验证码，开始自动识别...")
                # 根据是否启用「強制重試」決定最多重試次數
                max_ocr_attempts = 5 if self.ocr_captcha_force_submit else 2
                attempt = 0

                while attempt < max_ocr_attempts:
                    attempt += 1
                    # 每次都获取最新的验证码图片 URL（避免 reload 之后 src 没同步）
                    try:
                        captcha_img = self.driver.find_element(By.ID, "TicketForm_verifyCode-image")
                        captcha_url = captcha_img.get_attribute("src")
                    except Exception as e:
                        print(f"⚠️ 获取验证码图片失败: {str(e)}")
                        break

                    if not captcha_url:
                        print("⚠️ 验证码图片 URL 为空，无法进行 OCR")
                        break

                    print(f"🔁 OCR 识别尝试 {attempt}/{max_ocr_attempts}，验证码地址: {captcha_url}")
                    try:
                        # _tixcraft_auto_ocr 内部会：
                        # 1. 下載圖片
                        # 2. 用 ddddocr 辨識
                        # 3. 調用 _tixcraft_keyin_captcha_code 輸入並（可選）自動提交
                        submitted = self._tixcraft_auto_ocr(captcha_url)
                    except Exception as e:
                        print(f"⚠️ OCR 识别过程异常: {str(e)}")
                        submitted = False

                    if submitted:
                        print("✅ OCR 已输入并尝试提交表单")
                        ocr_succeeded = True
                        break

                    # 识别或提交失败时，如果開啟強制重試，就換圖再試
                    if self.ocr_captcha_force_submit and attempt < max_ocr_attempts:
                        print("⚠️ OCR 识别或提交失败，重新加载验证码后重试...")
                        self._tixcraft_reload_captcha()
                        self._sleep_with_pause(0.5)
                    else:
                        print("⚠️ OCR 识别失败且不再重试")
                        break

                if not ocr_succeeded:
                    print("⚠️ OCR 自动识别未成功，将回退为手动输入验证码模式")

            # 如果未启用 OCR，或 OCR 最终失败，则走手动输入流程
            if not ocr_succeeded:
                print("[步骤5-2] 等待用户手动输入验证码...")
                try:
                    print("⚠️  请在浏览器中手动输入验证码")
                    print("    输入完成后，请在 GUI 界面点击「继续」按钮...")
                    self._wait_for_continue("验证码输入完成后继续...")

                    # 检查用户是否已输入验证码
                    try:
                        captcha_value = captcha_input.get_attribute("value")
                        if not captcha_value or len(captcha_value.strip()) == 0:
                            print("⚠️ 验证码可能未输入，但继续执行...")
                        else:
                            print(f"✅ 已检测到验证码输入: {captcha_value}")
                    except Exception:
                        print("⚠️ 无法检查验证码输入，但继续执行...")

                except TimeoutException:
                    print("❌ 找不到验证码输入框（手动模式）")
                    return False
                except Exception as e:
                    print(f"❌ 处理验证码失败（手动模式）: {str(e)}")
                    return False
            
            # 3. 自动勾选同意复选框
            print("[步骤5-3] 自动勾选同意复选框...")
            try:
                agree_checkbox = self.driver.find_element(By.ID, "TicketForm_agree")
                
                if not agree_checkbox.is_selected():
                    # 使用 JavaScript 点击，更可靠
                    self.driver.execute_script("arguments[0].click();", agree_checkbox)
                    
                    # 等待复选框被选中
                    try:
                        WebDriverWait(self.driver, 2).until(
                            lambda driver: agree_checkbox.is_selected()
                        )
                    except TimeoutException:
                        pass  # 可能已经选中
                    
                    print("✅ 已勾选同意复选框")
                else:
                    print("✅ 同意复选框已勾选")
                    
            except NoSuchElementException:
                print("❌ 找不到同意复选框")
                return False
            except Exception as e:
                print(f"❌ 勾选同意复选框失败: {str(e)}")
                return False
            
            # 4. 自動點擊提交按鈕並等待使用者完成支付
            print("[步骤5-4] 點擊提交按鈕並等待支付...")
            try:
                # 針對 tixcraft 目前頁面結構，優先使用精準 XPath：
                # //*[@id="form-ticket-ticket"]/div[4]/button[2]
                submit_xpath = "//*[@id='form-ticket-ticket']/div[4]/button[2]"
                try:
                    submit_button = WebDriverWait(self.driver, 10).until(
                        EC.element_to_be_clickable((By.XPATH, submit_xpath))
                    )
                    print("✅ 提交按钮已就绪（XPath 匹配，元素可點擊）")
                except TimeoutException:
                    # 如果 XPath 匹配失敗，再退回原本的 CSS 選擇器作為備援
                    submit_button = WebDriverWait(self.driver, 10).until(
                        EC.element_to_be_clickable(
                            (By.CSS_SELECTOR, "button.btn-primary.btn-green[type='submit']")
                        )
                    )
                    print("✅ 提交按钮已就绪（CSS 匹配，元素可點擊）")

                # 先捲動到畫面中央，避免被其他元素遮擋
                try:
                    self.driver.execute_script(
                        "arguments[0].scrollIntoView({block: 'center', inline: 'center'});",
                        submit_button,
                    )
                    # 滚动后短暂等待，确保滚动完成
                    time.sleep(0.1)  # 固定等待0.1秒，因为滚动是瞬间完成的
                except Exception:
                    pass

                # 優先使用 JavaScript 點擊，避免「is not clickable」問題
                try:
                    self.driver.execute_script("arguments[0].click();", submit_button)
                    print("✅ 已透過 JavaScript 點擊提交按鈕")
                except Exception as js_err:
                    print(f"⚠️ JavaScript 點擊提交按鈕失敗，改用 WebDriver.click(): {js_err}")
                    try:
                        submit_button.click()
                        print("✅ 已透過 WebDriver.click() 點擊提交按鈕")
                    except Exception as wd_err:
                        print(f"❌ 提交按鈕點擊仍然失敗: {wd_err}")
                        return False
                
                # 记录当前 URL
                current_url = self.driver.current_url
                self.final_url = current_url
                
                # 等待用户完成支付信息输入
                self._wait_for_continue("完成支付信息输入后继续...")
                
                # 等待最终确认或完成（可选，等待页面再次跳转或特定元素出现）
                print("\n等待支付完成...")
                try:
                    # 等待页面再次跳转（表示支付可能已完成）或等待较长时间让用户完成
                    WebDriverWait(self.driver, 300).until(  # 最多等待5分钟
                        lambda driver: driver.current_url != current_url
                    )
                    self.final_url = self.driver.current_url
                    print(f"✅ 页面已跳转，当前页面: {self.final_url}")
                except TimeoutException:
                    print("⚠️ 等待超时，但继续执行...")
                    self.final_url = self.driver.current_url
                
                return True
                
            except NoSuchElementException:
                print("❌ 找不到提交按钮")
                return False
            except Exception as e:
                print(f"❌ 点击提交按钮失败: {str(e)}")
                return False
            
        except Exception as e:
            print(f"❌ 步骤5异常: {str(e)}")
            import traceback
            traceback.print_exc()
            return False
    
    def _tixcraft_auto_ocr(self, captcha_url: str) -> bool:
        """
        简化版 OCR 处理逻辑：只尝试一次 ddddocr，失败就直接返回 False
        
        Args:
            captcha_url: 验证码图片URL
            
        Returns:
            bool: 是否成功提交表单（True 表示已自动提交，False 表示需要人工输入）
        """
        print("开始使用 ddddocr 识别验证码...")
        
        # 先获取验证码图片
        img_bytes = None
        try:
            non_browser = NonBrowser()
            non_browser.set_cookies(self.driver.get_cookies())
            img_bytes = non_browser.request_captcha(captcha_url)
        except Exception as e:
            print(f"⚠️ 获取验证码失败: {str(e)}")
            return False
        
        if not img_bytes:
            print("⚠️ 无法获取验证码图片")
            return False
        
        # 尝试使用 ddddocr（只尝试一次）
        ocr_answer = None
        if self.ocr is not None:
            try:
                # ddddocr 的 classification 方法接受 bytes
                ocr_answer = self.ocr.classification(img_bytes)
            except Exception as exc:
                print(f"⚠️ ddddocr 识别异常: {str(exc)}")
                return False
        else:
            print("⚠️ ddddocr 未初始化")
            return False
        
        # 处理识别结果
        if ocr_answer is not None and len(ocr_answer.strip()) > 0:
            ocr_answer = ocr_answer.strip()
            print(f"✅ OCR 识别结果: {ocr_answer}")
            
            if len(ocr_answer) == 4:  # 验证码通常是4个字符
                # 只輸入驗證碼，不自動提交表單
                code_ok = self._tixcraft_keyin_captcha_code(
                    ocr_answer, auto_submit=False
                )
                # 返回 True 代表 OCR 已成功輸入驗證碼（後續流程繼續由 step5 處理勾選同意與送出）
                return bool(code_ok)
            else:
                print(f"⚠️ OCR 识别失败，验证码长度不正确（期望4个字符，实际: {len(ocr_answer)}）")
                return False
        
        # ddddocr 识别失败
        print("❌ ddddocr 识别失败")
        return False
    
    def _tixcraft_keyin_captcha_code(self, answer: Optional[str] = None, auto_submit: bool = False) -> bool:
        """
        输入验证码
        
        Args:
            answer: 验证码答案，如果为 None 则等待用户手动输入
            auto_submit: 是否自动提交表单
            
        Returns:
            bool: 是否成功提交表单
        """
        try:
            captcha_input = self.driver.find_element(By.ID, "TicketForm_verifyCode")
            
            if answer:
                captcha_input.clear()
                captcha_input.send_keys(answer)
                print(f"✅ 已输入验证码: {answer}")
                
                # 等待输入完成（验证值已设置）
                try:
                    WebDriverWait(self.driver, 2).until(
                        lambda driver: captcha_input.get_attribute('value') == answer
                    )
                except TimeoutException:
                    pass  # 可能已经输入成功
                
                if auto_submit:
                    # （目前流程不再使用 auto_submit，自動送出邏輯保留但不會被調用）
                    try:
                        agree_checkbox = self.driver.find_element(By.ID, "TicketForm_agree")
                        if not agree_checkbox.is_selected():
                            self.driver.execute_script("arguments[0].click();", agree_checkbox)
                            # 等待复选框被选中
                            try:
                                WebDriverWait(self.driver, 1).until(
                                    lambda driver: agree_checkbox.is_selected()
                                )
                            except TimeoutException:
                                pass
                        
                        submit_button = self.driver.find_element(By.CSS_SELECTOR, "button.btn-primary.btn-green[type='submit']")
                        current_url = self.driver.current_url
                        self.driver.execute_script("arguments[0].click();", submit_button)
                        print("✅ 已自动提交表单")
                        
                        # 等待页面跳转
                        try:
                            WebDriverWait(self.driver, 10).until(
                                lambda driver: driver.current_url != current_url
                            )
                        except TimeoutException:
                            pass
                        
                        return True
                    except Exception as e:
                        print(f"⚠️ 自动提交失败: {str(e)}")
                        return False
                else:
                    # 只輸入驗證碼，不自動提交
                    return True
            else:
                # 等待用户手动输入
                print("请手动输入验证码...")
                input("输入完成后按 Enter 继续...")
                captcha_value = captcha_input.get_attribute('value')
                if captcha_value and len(captcha_value.strip()) > 0:
                    print(f"✅ 已输入验证码: {captcha_value}")
                    return False
                else:
                    print("⚠️ 验证码未输入")
                    return False
                    
        except Exception as e:
            print(f"❌ 输入验证码失败: {str(e)}")
            return False
    
    def _tixcraft_reload_captcha(self):
        """重新加载验证码"""
        try:
            captcha_img = self.driver.find_element(By.ID, "TicketForm_verifyCode-image")
            old_src = captcha_img.get_attribute('src')
            
            self.driver.execute_script("arguments[0].click();", captcha_img)
            
            # 等待验证码图片 src 改变（表示已重新加载）
            try:
                WebDriverWait(self.driver, 3).until(
                    lambda driver: captcha_img.get_attribute('src') != old_src
                )
            except TimeoutException:
                pass  # 可能已经重新加载
            
            print("✅ 已重新加载验证码")
        except Exception as e:
            print(f"⚠️ 重新加载验证码失败: {str(e)}")


def main():
    """主程序入口"""
    # 示例使用
    base_url = "https://tixcraft.com/activity/detail/26_twice"
    target_date = "2026/03/20 (Fri.) 19:00"
    preferred_areas = [4800, 3800, 2800, 1800, 6800]  # 优先选择的区域，从最优先开始
    ticket_count = 2  # 要购买的票数
    
    bot = TicketBot(
        base_url=base_url,
        target_date=target_date,
        preferred_areas=preferred_areas,
        ticket_count=ticket_count,
        ocr_captcha_with_submit=True,
        ocr_captcha_force_submit=False,
        headless=False,
        browser="chrome"
    )
    
    try:
        # 运行抢票流程
        success = bot.run()
        
        if success:
            print(f"\n🎉 抢票流程完成！最终页面: {bot.final_url}")
            print("\n⚠️ 注意: 浏览器将保持打开状态，你可以手动完成后续操作")
            print("按 Enter 键关闭浏览器...")
            input()
        else:
            print("\n😞 抢票流程失败")
    finally:
        # 不自动关闭浏览器，让用户可以手动处理
        print("\n⚠️  程序结束，浏览器将保持打开状态")
        print("    如需关闭浏览器，请手动关闭或调用 bot.close()")
        # bot.close()  # 注释掉自动关闭，让用户手动处理


if __name__ == "__main__":
    main()

