# 抢票机器人

一个基于 Selenium 的自动化抢票程序，可以自动完成从访问页面到选择场次的整个流程。支持手动登录功能。

## 功能特点

- ✅ 使用 Selenium 自动化浏览器操作
- ✅ 自动访问抢票页面
- ✅ 自动找到并点击「立即购票」按钮
- ✅ 自动等待场次列表展开
- ✅ 自动匹配目标日期并点击「立即订购」按钮
- ✅ 自动按优先级选择区域并点击有空位的位置
- ✅ 智能选择剩余座位数最多的位置
- ✅ 自动选择票数并填写购票表单
- ✅ 支持验证码识别（OCR）或手动输入
- ✅ 自动勾选同意并提交表单
- ✅ 失败自动重试机制
- ✅ 支持手动登录（浏览器窗口保持打开）

## 前置要求

1. **Python 3.7+**
2. **浏览器**（二选一）：
   - **Chrome 浏览器** + **ChromeDriver** - 已放置在 `webdriver/chromedriver` 目录下
   - **Firefox 浏览器** + **GeckoDriver** - 已放置在 `webdriver/geckodriver` 目录下

## 安装依赖

### 基础依赖（必需）

```bash
pip install -r requirements.txt
```

### 验证码识别（可选，推荐）

如果你想启用自动验证码识别功能，推荐使用 `ddddocr`（识别准确率更高）：

```bash
pip install ddddocr
```

**注意**: 
- 如果不安装 `ddddocr`，程序会在验证码步骤暂停，让你手动输入验证码
- `ddddocr` 是专门用于验证码识别的库，比传统的 OCR 工具更准确

## 使用方法

### 方法1: 直接运行

修改 `ticket_bot.py` 中的 `main()` 函数，设置你的网址、日期、优先区域和票数：

```python
base_url = "https://tixcraft.com/activity/detail/26_energy"
target_date = "2026/01/10 (六)  19:30"
preferred_areas = [4200, 3800, 3200]  # 优先选择的区域，从最优先开始
ticket_count = 2  # 要购买的票数
```

然后运行：

```bash
python ticket_bot.py
```

程序会打开浏览器窗口（Chrome 或 Firefox），你可以：
- 在需要时手动登录账号
- 观察程序执行过程
- 程序完成后手动完成后续操作

### 方法2: 作为模块使用

```python
from ticket_bot import TicketBot

bot = TicketBot(
    base_url="https://tixcraft.com/activity/detail/26_energy",
    target_date="2026/01/10 (六)  19:30",
    preferred_areas=[4200, 3800, 3200],  # 优先选择的区域，从最优先开始
    ticket_count=2,  # 要购买的票数
    ocr_captcha_with_submit=True,  # OCR 识别成功后自动提交
    ocr_captcha_force_submit=False,  # OCR 识别失败时不强制重新识别
    headless=False,  # False 显示浏览器窗口，True 隐藏窗口
    browser="firefox"  # "chrome" 或 "firefox"
)

try:
    success = bot.run()
    if success:
        print("抢票流程完成！")
        # 浏览器会保持打开，你可以手动操作
        input("按 Enter 关闭浏览器...")
finally:
    bot.close()
```

## 工作流程

1. **步骤1**: 访问初始页面，找到「立即购票」按钮并点击
2. **步骤2**: 等待场次列表（gameList）展开
3. **步骤3**: 在列表中找到匹配目标日期的场次，点击「立即订购」按钮
4. **步骤4**: 按优先级选择区域，找到有空位的位置（优先选择剩余座位数最多的），并点击
5. **步骤5**: 选择票数、输入验证码、勾选同意并提交表单

任何步骤失败都会自动从头开始重试，最多重试10次。

### 步骤4详细说明

- 程序会按照你提供的 `preferred_areas` 数组顺序查找区域
- 对于每个区域，程序会查找所有有空位的位置（显示 "seat(s) remaining"）
- 在同一区域内，程序会优先选择剩余座位数最多的位置
- 如果当前优先区域没有空位，会自动尝试下一个优先区域

### 步骤5详细说明

- **选择票数**: 程序会自动从下拉菜单选择你指定的票数
- **验证码处理**: 
  - 如果安装了 `ddddocr`，程序会尝试自动识别验证码（使用 cookies 获取验证码图片）
  - 如果识别成功且长度为4个字符，会自动输入验证码
  - 如果 `ocr_captcha_with_submit=True`，识别成功后会自动勾选同意并提交表单
  - 如果识别失败或未安装 `ddddocr`，程序会暂停并提示你手动输入验证码
  - 支持验证码重新加载和重试机制
- **勾选同意**: 程序会自动勾选同意复选框
- **提交表单**: 程序会自动点击提交按钮

## 注意事项

- 请确保网络连接正常
- 日期格式需要与网页上显示的格式一致（例如：`2026/01/10 (六)  19:30`）
- 区域数字需要与网页上显示的格式一致（例如：`4200` 对应 `4200區`）
- `preferred_areas` 参数是必需的，需要提供至少一个区域数字
- `ticket_count` 参数指定要购买的票数，默认为 1
- 票数不能超过下拉菜单中的最大可选数量
- 程序会自动处理相对路径和绝对路径的URL
- 验证码识别使用 `ddddocr` 库，识别准确率较高
- 如果 OCR 识别失败，程序会自动重试（最多3次）
- 如果多次识别失败，程序会暂停让你手动输入验证码
- 如果网站需要登录，程序会在打开浏览器后暂停，你可以手动登录后再继续
- WebDriver 路径已配置：
  - Chrome: `webdriver/chromedriver`
  - Firefox: `webdriver/geckodriver`
- 如果使用 macOS，可能需要先执行：
  ```bash
  chmod +x webdriver/chromedriver
  chmod +x webdriver/geckodriver
  ```
- 在 `main()` 函数中可以通过 `browser="chrome"` 或 `browser="firefox"` 选择使用的浏览器

