#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抢票机器人图形界面
"""
import os
import sys
import json
from pathlib import Path
# 抑制 macOS 输入法相关的警告
if sys.platform == 'darwin':
    os.environ['PYTHONUNBUFFERED'] = '1'
    # 抑制 IMK 相关的警告
    import warnings
    warnings.filterwarnings('ignore', category=RuntimeWarning, message='.*IMK.*')

import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
import threading
from ticket_bot import TicketBot

# 配置文件路径
CONFIG_FILE = Path(__file__).parent / "ticket_bot_config.json"


class TicketBotGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("抢票机器人")
        self.root.geometry("900x750")
        
        self.bot = None
        self.bot_thread = None
        self.is_running = False
        # 标记当前是否处于「等待用户操作」状态（例如等待点击「继续」）
        self.is_waiting = False
        # 保存從 Bot 傳來的所有 Find tickets 連結
        self.step4_links = []
        
        self.create_widgets()
        self.load_config()  # 加载保存的配置
        self._bind_shortcuts()  # 綁定快捷鍵（如 Cmd/Ctrl + A 全選）
        
        # 绑定窗口关闭事件，保存配置
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        
    def create_widgets(self):
        """创建界面组件"""
        # 主框架
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # 配置网格权重
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main_frame.columnconfigure(1, weight=1)
        
        # 1. 抢票网址
        ttk.Label(main_frame, text="抢票网址:").grid(row=0, column=0, sticky=tk.W, pady=5)
        self.url_entry = ttk.Entry(main_frame, width=60)
        self.url_entry.grid(row=0, column=1, sticky=(tk.W, tk.E), pady=5, padx=5)
        self.url_entry.insert(0, "https://tixcraft.com/activity/detail/26_twice")
        
        # 2. 活动名称
        ttk.Label(main_frame, text="活动名称:").grid(row=1, column=0, sticky=tk.W, pady=5)
        self.activity_name_entry = ttk.Entry(main_frame, width=60)
        self.activity_name_entry.grid(row=1, column=1, sticky=(tk.W, tk.E), pady=5, padx=5)
        # 绑定 KeyRelease 事件，在粘贴后检查并清理重复内容
        self.activity_name_entry.bind('<KeyRelease>', self._check_duplicate_activity_name)
        self.activity_name_entry.bind('<ButtonRelease>', self._check_duplicate_activity_name)
        ttk.Label(main_frame, text="例如: TWICE＜THIS IS FOR＞WORLD TOUR IN TAIPEI", 
                 font=("Arial", 8), foreground="gray").grid(row=2, column=1, sticky=tk.W, padx=5)
        
        # 3. 场次选择
        ttk.Label(main_frame, text="场次选择:").grid(row=3, column=0, sticky=tk.W, pady=5)
        game_select_frame = ttk.Frame(main_frame)
        game_select_frame.grid(row=3, column=1, sticky=tk.W, padx=5)
        
        self.game_selection_var = tk.StringVar(value="any")
        self.any_game_radio = ttk.Radiobutton(
            game_select_frame,
            text="任意场次",
            variable=self.game_selection_var,
            value="any",
            command=self.toggle_game_selection
        )
        self.any_game_radio.pack(side=tk.LEFT, padx=5)
        
        self.specific_game_radio = ttk.Radiobutton(
            game_select_frame,
            text="特定场次",
            variable=self.game_selection_var,
            value="specific",
            command=self.toggle_game_selection
        )
        self.specific_game_radio.pack(side=tk.LEFT, padx=5)
        
        # 4. 日期输入区域（仅特定场次模式显示）
        self.date_frame = ttk.Frame(main_frame)
        self.date_frame.grid(row=4, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=5, padx=5)
        self.date_frame.columnconfigure(1, weight=1)
        self.date_frame.grid_remove()  # 默认隐藏
        
        ttk.Label(self.date_frame, text="日期列表:").grid(row=0, column=0, sticky=tk.W, padx=5)
        
        # 日期输入框容器（可滚动）
        date_container_frame = ttk.Frame(self.date_frame)
        date_container_frame.grid(row=0, column=1, sticky=(tk.W, tk.E), padx=5)
        date_container_frame.columnconfigure(0, weight=1)
        
        # 创建滚动框架用于日期输入框
        self.date_canvas = tk.Canvas(date_container_frame, height=100)
        self.date_scrollbar = ttk.Scrollbar(date_container_frame, orient="vertical", command=self.date_canvas.yview)
        self.date_scrollable_frame = ttk.Frame(self.date_canvas)
        
        self.date_scrollable_frame.bind(
            "<Configure>",
            lambda e: self.date_canvas.configure(scrollregion=self.date_canvas.bbox("all"))
        )
        
        self.date_canvas.create_window((0, 0), window=self.date_scrollable_frame, anchor="nw")
        self.date_canvas.configure(yscrollcommand=self.date_scrollbar.set)
        
        self.date_canvas.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        self.date_scrollbar.grid(row=0, column=1, sticky=(tk.N, tk.S))
        date_container_frame.rowconfigure(0, weight=1)
        
        # 日期输入框列表
        self.date_entries = []
        self.add_date_entry()  # 添加第一个日期输入框
        
        # 添加/删除日期按钮
        date_button_frame = ttk.Frame(self.date_frame)
        date_button_frame.grid(row=1, column=1, sticky=tk.W, padx=5, pady=5)
        
        self.add_date_button = ttk.Button(date_button_frame, text="+ 添加日期", 
                                          command=self.add_date_entry, width=12)
        self.add_date_button.pack(side=tk.LEFT, padx=5)
        
        self.remove_date_button = ttk.Button(date_button_frame, text="- 删除日期", 
                                             command=self.remove_date_entry, width=12)
        self.remove_date_button.pack(side=tk.LEFT, padx=5)
        
        ttk.Label(self.date_frame, text="日期格式: 2026/03/20 (Fri.) 19:00", 
                 font=("Arial", 8), foreground="gray").grid(row=2, column=1, sticky=tk.W, padx=5)
        
        # 5. 优先区域（价位）
        ttk.Label(main_frame, text="优先区域（价位）:").grid(row=5, column=0, sticky=tk.W, pady=5)
        areas_frame = ttk.Frame(main_frame)
        areas_frame.grid(row=5, column=1, sticky=(tk.W, tk.E), pady=5, padx=5)
        areas_frame.columnconfigure(1, weight=1)
        
        self.select_all_areas_var = tk.BooleanVar(value=True)  # 默认勾选
        self.select_all_checkbox = ttk.Checkbutton(
            areas_frame, 
            text="选择所有区域（排除负面文字）", 
            variable=self.select_all_areas_var,
            command=self.toggle_areas_entry
        )
        self.select_all_checkbox.grid(row=0, column=0, sticky=tk.W, padx=(0, 10))
        
        self.areas_entry = ttk.Entry(areas_frame, width=50)
        self.areas_entry.grid(row=0, column=1, sticky=(tk.W, tk.E), padx=5)
        self.areas_entry.insert(0, "4800, 3800, 2800, 1800, 6800")
        
        # 初始化时调用一次，确保界面状态正确（在 areas_entry 创建之后）
        self.toggle_areas_entry()
        
        ttk.Label(main_frame, text="留空或勾选「选择所有区域」= 选择所有区域（排除负面文字）", 
                 font=("Arial", 8), foreground="gray").grid(row=6, column=1, sticky=tk.W, padx=5)
        ttk.Label(main_frame, text="否则用逗号分隔价位，例如: 4800, 3800, 2800", 
                 font=("Arial", 8), foreground="gray").grid(row=7, column=1, sticky=tk.W, padx=5)
        
        # 6. 票数
        ttk.Label(main_frame, text="票数:").grid(row=8, column=0, sticky=tk.W, pady=5)
        self.ticket_count_entry = ttk.Entry(main_frame, width=60)
        self.ticket_count_entry.grid(row=8, column=1, sticky=(tk.W, tk.E), pady=5, padx=5)
        self.ticket_count_entry.insert(0, "2")
        
        # 7. 负面文字（排除区域）
        ttk.Label(main_frame, text="排除区域文字:").grid(row=9, column=0, sticky=tk.W, pady=5)
        self.negative_text_entry = ttk.Entry(main_frame, width=60)
        self.negative_text_entry.grid(row=9, column=1, sticky=(tk.W, tk.E), pady=5, padx=5)
        self.negative_text_entry.insert(0, "")
        ttk.Label(main_frame, text="如果区域文本包含此文字则跳过（留空则不排除）", 
                 font=("Arial", 8), foreground="gray").grid(row=10, column=1, sticky=tk.W, padx=5)
        
        # 8. 执行模式
        ttk.Label(main_frame, text="执行模式:").grid(row=11, column=0, sticky=tk.W, pady=5)
        self.mode_frame = ttk.Frame(main_frame)
        self.mode_frame.grid(row=11, column=1, sticky=tk.W, padx=5)
        
        self.execution_mode_var = tk.StringVar(value="full")
        self.execution_mode_var.trace('w', self.on_mode_change)  # 监听模式变化
        self.full_mode_radio = ttk.Radiobutton(self.mode_frame, text="完整流程（从步骤1开始）", 
                       variable=self.execution_mode_var, value="full")
        self.full_mode_radio.pack(side=tk.LEFT, padx=5)
        self.step4_mode_radio = ttk.Radiobutton(self.mode_frame, text="从步骤4开始（刷新找票）", 
                       variable=self.execution_mode_var, value="step4")
        self.step4_mode_radio.pack(side=tk.LEFT, padx=5)
        
        # 9. OCR 验证码设置（與執行模式同一風格對齊）
        ttk.Label(main_frame, text="验证码侦测:").grid(row=12, column=0, sticky=tk.W, pady=5)
        ocr_frame = ttk.Frame(main_frame)
        ocr_frame.grid(row=12, column=1, sticky=tk.W, padx=5)
        
        self.ocr_enabled_var = tk.BooleanVar(value=False)
        self.ocr_force_retry_var = tk.BooleanVar(value=True)
        
        self.ocr_enabled_check = ttk.Checkbutton(
            ocr_frame,
            text="启用 OCR 自动侦测",
            variable=self.ocr_enabled_var
        )
        self.ocr_enabled_check.pack(side=tk.LEFT, padx=(0, 10))
        
        self.ocr_force_retry_check = ttk.Checkbutton(
            ocr_frame,
            text="验证码错误时自动换图重试",
            variable=self.ocr_force_retry_var
        )
        self.ocr_force_retry_check.pack(side=tk.LEFT)
        
        # 10. 步骤4模式专用网址（仅步骤4模式显示）
        self.step4_url_frame = ttk.Frame(main_frame)
        self.step4_url_frame.grid(row=13, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=5, padx=5)
        self.step4_url_frame.columnconfigure(1, weight=1)
        self.step4_url_frame.grid_remove()  # 默认隐藏
        
        ttk.Label(self.step4_url_frame, text="区域选择页面网址:").grid(row=0, column=0, sticky=tk.W, padx=5)
        self.step4_url_entry = ttk.Entry(self.step4_url_frame, width=60)
        self.step4_url_entry.grid(row=0, column=1, sticky=(tk.W, tk.E), padx=5)
        self.step4_url_entry.insert(0, "")
        ttk.Label(self.step4_url_frame, text="（步骤3完成后的区域选择页面 URL）", 
                 font=("Arial", 8), foreground="gray").grid(row=1, column=1, sticky=tk.W, padx=5)
        
        # 顯示可用的 Find tickets 連結列表（供刷新找票模式選用）
        ttk.Label(self.step4_url_frame, text="可用 Find tickets 連結（雙擊可套用到上方網址）:", 
                 font=("Arial", 8), foreground="gray").grid(row=2, column=0, sticky=tk.W, padx=5, pady=(5, 0), columnspan=2)
        self.step4_links_listbox = tk.Listbox(self.step4_url_frame, height=4)
        self.step4_links_listbox.grid(row=3, column=0, columnspan=2, sticky=(tk.W, tk.E), padx=5, pady=(2, 0))
        # 綁定雙擊事件：將選中的連結套用到 step4_url_entry
        self.step4_links_listbox.bind('<Double-Button-1>', self.on_step4_link_double_click)
        # 允許列表水平擴展
        self.step4_url_frame.rowconfigure(3, weight=0)
        
        # 11. 刷新频率（仅步骤4模式）
        self.refresh_frame = ttk.Frame(main_frame)
        self.refresh_frame.grid(row=14, column=0, columnspan=2, sticky=tk.W, pady=5, padx=5)
        self.refresh_frame.grid_remove()  # 默认隐藏
        
        ttk.Label(self.refresh_frame, text="刷新频率（秒）:").pack(side=tk.LEFT, padx=5)
        self.refresh_interval_entry = ttk.Entry(self.refresh_frame, width=10)
        self.refresh_interval_entry.pack(side=tk.LEFT, padx=5)
        self.refresh_interval_entry.insert(0, "2")
        ttk.Label(self.refresh_frame, text="（仅在「从步骤4开始」模式下有效）", 
                 font=("Arial", 8), foreground="gray").pack(side=tk.LEFT, padx=5)
        
        # 12. 控制按钮框架
        button_frame = ttk.Frame(main_frame)
        button_frame.grid(row=15, column=0, columnspan=2, pady=20)
        
        # 第一个按钮：开始抢票/从头开始
        self.start_button = ttk.Button(button_frame, text="开始抢票", 
                                       command=self.start_bot, width=15)
        self.start_button.pack(side=tk.LEFT, padx=5)
        
        # 第二个按钮：暂停/继续
        self.pause_button = ttk.Button(button_frame, text="暂停", 
                                       command=self.pause_bot, width=15, state=tk.DISABLED)
        self.pause_button.pack(side=tk.LEFT, padx=5)
        
        # 第三个按钮：重新设定
        self.reset_button = ttk.Button(button_frame, text="重新设定", 
                                      command=self.reset_settings, width=15)
        self.reset_button.pack(side=tk.LEFT, padx=5)
        
        # 13. 状态显示
        ttk.Label(main_frame, text="运行状态:").grid(row=16, column=0, sticky=tk.W, pady=5)
        self.status_label = ttk.Label(main_frame, text="未运行", foreground="gray")
        self.status_label.grid(row=16, column=1, sticky=tk.W, padx=5)
        
        # 14. 日志输出区域
        ttk.Label(main_frame, text="运行日志:").grid(row=17, column=0, sticky=(tk.W, tk.N), pady=5)
        self.log_text = scrolledtext.ScrolledText(main_frame, width=80, height=20, 
                                                   wrap=tk.WORD, state=tk.DISABLED)
        self.log_text.grid(row=17, column=1, sticky=(tk.W, tk.E, tk.N, tk.S), pady=5, padx=5)
        main_frame.rowconfigure(17, weight=1)
    
    def _bind_shortcuts(self):
        """绑定常用快捷键（如 Cmd/Ctrl + A 全选）"""
        # Entry 全選：Cmd+A（macOS）、Ctrl+A（Windows/Linux）
        self.root.bind_class("Entry", "<Command-a>", self._on_entry_select_all)
        self.root.bind_class("Entry", "<Command-A>", self._on_entry_select_all)
        self.root.bind_class("Entry", "<Control-a>", self._on_entry_select_all)
        self.root.bind_class("Entry", "<Control-A>", self._on_entry_select_all)
        
        # Text/ScrolledText 全選（例如日誌區域）
        self.root.bind_class("Text", "<Command-a>", self._on_text_select_all)
        self.root.bind_class("Text", "<Command-A>", self._on_text_select_all)
        self.root.bind_class("Text", "<Control-a>", self._on_text_select_all)
        self.root.bind_class("Text", "<Control-A>", self._on_text_select_all)
    
    def _on_entry_select_all(self, event):
        """Entry 中全選（Cmd/Ctrl + A）"""
        widget = event.widget
        try:
            widget.select_range(0, tk.END)
            widget.icursor(tk.END)
        except Exception:
            pass
        # 阻止事件繼續傳遞，避免觸發預設行為
        return "break"
    
    def _on_text_select_all(self, event):
        """Text/ScrolledText 中全選（Cmd/Ctrl + A）"""
        widget = event.widget
        try:
            widget.tag_add("sel", "1.0", "end-1c")
            widget.mark_set("insert", "end-1c")
        except Exception:
            pass
        return "break"
        
    def _check_duplicate_activity_name(self, event=None):
        """检查并清理活动名称输入框中的重复内容"""
        try:
            # 检查输入框是否存在且可用
            if not hasattr(self, 'activity_name_entry') or not self.activity_name_entry.winfo_exists():
                return
                
            current_text = self.activity_name_entry.get()
            if not current_text:
                return
            
            # 检查是否有重复的内容（内容被复制了两次）
            # 如果文本长度是偶数，且前半部分和后半部分相同
            text_length = len(current_text)
            if text_length > 0 and text_length % 2 == 0:
                half_length = text_length // 2
                first_half = current_text[:half_length]
                second_half = current_text[half_length:]
                
                # 如果前后两部分完全相同，说明是重复粘贴
                if first_half == second_half:
                    # 只保留一半
                    self.activity_name_entry.delete(0, tk.END)
                    self.activity_name_entry.insert(0, first_half)
                    return
            
            # 检查是否有其他形式的重复（例如：ABCABC 模式）
            # 尝试找到最短的重复模式
            for pattern_len in range(1, text_length // 2 + 1):
                pattern = current_text[:pattern_len]
                # 检查文本是否由这个模式重复组成
                repeats = text_length // pattern_len
                if repeats > 1 and pattern * repeats == current_text:
                    # 找到重复模式，只保留一份
                    self.activity_name_entry.delete(0, tk.END)
                    self.activity_name_entry.insert(0, pattern)
                    return
                    
        except (tk.TclError, AttributeError, Exception):
            # 忽略任何错误，不影响正常输入
            pass
    
    def toggle_game_selection(self):
        """切换场次选择模式"""
        if self.game_selection_var.get() == "specific":
            # 特定场次：显示日期输入区域
            self.date_frame.grid()
        else:
            # 任意场次：隐藏日期输入区域
            self.date_frame.grid_remove()
    
    def add_date_entry(self):
        """添加一个日期输入框"""
        date_entry_frame = ttk.Frame(self.date_scrollable_frame)
        date_entry_frame.pack(fill=tk.X, padx=5, pady=2)
        
        date_entry = ttk.Entry(date_entry_frame, width=40)
        date_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        if len(self.date_entries) == 0:
            date_entry.insert(0, "2026/03/20 (Fri.) 19:00")
        
        self.date_entries.append({
            'frame': date_entry_frame,
            'entry': date_entry
        })
        
        # 更新滚动区域
        self.date_canvas.update_idletasks()
        self.date_canvas.configure(scrollregion=self.date_canvas.bbox("all"))
    
    def remove_date_entry(self):
        """删除最后一个日期输入框"""
        if len(self.date_entries) > 1:
            last_entry = self.date_entries.pop()
            last_entry['frame'].destroy()
            # 更新滚动区域
            self.date_canvas.update_idletasks()
            self.date_canvas.configure(scrollregion=self.date_canvas.bbox("all"))
        else:
            messagebox.showwarning("警告", "至少需要保留一个日期输入框")
    
    def on_mode_change(self, *args):
        """执行模式改变时的处理"""
        mode = self.execution_mode_var.get()
        if mode == "step4":
            # 显示步骤4专用输入框
            self.step4_url_frame.grid()
            self.refresh_frame.grid()
        else:
            # 隐藏步骤4专用输入框
            self.step4_url_frame.grid_remove()
            self.refresh_frame.grid_remove()
    
    def toggle_areas_entry(self):
        """切换区域输入框的启用/禁用状态"""
        if self.select_all_areas_var.get():
            self.areas_entry.config(state=tk.DISABLED)
            self.areas_entry.delete(0, tk.END)
        else:
            self.areas_entry.config(state=tk.NORMAL)
            if not self.areas_entry.get():
                self.areas_entry.insert(0, "4800, 3800, 2800, 1800, 6800")
    
    def log(self, message):
        """添加日志消息"""
        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)
        self.root.update_idletasks()
        
    def start_bot(self):
        """开始抢票或从头开始"""
        # 如果程序正在运行，点击"从头开始"按钮會使用「最新 GUI 設定」重新執行流程
        if self.is_running:
            # 先把最新設定套用到現有 bot
            if self.bot:
                self._apply_settings_to_bot()
                # 按下「从头开始」也要儲存當前設定
                self.save_config()
            
            # 如果浏览器已打开，直接导航到新的活动页面并从步骤1开始
            if self.bot and self.bot.driver:
                try:
                    base_url = self.url_entry.get().strip()
                    if base_url:
                        self.log("\n" + "="*50)
                        self.log("🔄 从头开始：使用最新设定重新导航到活动页面...")
                        self.log(f"网址: {base_url}")
                        # 更新 bot 的 base_url
                        self.bot.base_url = base_url
                        # 导航到活动页面
                        self.bot.driver.get(base_url)
                        # 等待页面加载
                        import time
                        time.sleep(2)
                        self.log("✅ 已重新导航到活动页面，从步骤1开始...")
                        self.log("="*50)
                        # 設定標誌，讓 run_bot 從步驟 1 開始，並使用已更新的設定
                        self.bot.restart_from_step1 = True
                        # 啟動新的執行緒來跑 bot（使用同一個 bot 實例，但已更新設定）
                        self.bot_thread = threading.Thread(target=self.run_bot, daemon=True)
                        self.bot_thread.start()
                        return
                except Exception as e:
                    self.log(f"⚠️ 重新导航失败: {str(e)}")
            
            # 如果浏览器未打开或导航失败，停止当前程序并重新启动一個新的 bot
            self.is_running = False
            # 不主動關閉現有瀏覽器，讓使用者自行處理
            # 重置 UI，再按正常啟動流程建立新 bot
            self.reset_ui()
            self.is_running = True
            self.start_button.config(text="从头开始", state=tk.NORMAL)
        else:
            # 正常首次启动
            self.is_running = True
        
        # 获取输入参数
        try:
            base_url = self.url_entry.get().strip()
            activity_name = self.activity_name_entry.get().strip()
            game_selection = self.game_selection_var.get()  # "any" 或 "specific"
            specific_game = (game_selection == "specific")
            
            # 获取日期列表（仅特定场次模式）
            target_dates = []
            if specific_game:
                for date_item in self.date_entries:
                    date_value = date_item['entry'].get().strip()
                    if date_value:
                        target_dates.append(date_value)
                if len(target_dates) == 0:
                    messagebox.showerror("错误", "特定场次模式下，请至少填写一个日期")
                    return
            
            areas_str = self.areas_entry.get().strip()
            ticket_count_str = self.ticket_count_entry.get().strip()
            execution_mode = self.execution_mode_var.get()
            
            # 验证输入
            if execution_mode == "full":
                if not base_url:
                    messagebox.showerror("错误", "请输入抢票网址")
                    return
                if not activity_name:
                    messagebox.showerror("错误", "请输入活动名称")
                    return
                if not areas_str and not self.select_all_areas_var.get():
                    messagebox.showerror("错误", "请输入优先区域（价位）或勾选「选择所有区域」")
                    return
            else:  # step4 模式
                step4_url = self.step4_url_entry.get().strip()
                if not step4_url:
                    messagebox.showerror("错误", "请输入区域选择页面网址（步骤3完成后的页面 URL）")
                    return
                if not areas_str and not self.select_all_areas_var.get():
                    messagebox.showerror("错误", "请输入优先区域（价位）或勾选「选择所有区域」")
                    return
            
            if not ticket_count_str:
                messagebox.showerror("错误", "请输入票数")
                return
            
            # 解析优先区域
            if self.select_all_areas_var.get() or not areas_str:
                preferred_areas = []
                self.log("✅ 将选择所有区域（排除负面文字）")
            else:
                try:
                    preferred_areas = [int(x.strip()) for x in areas_str.split(',') if x.strip()]
                    if len(preferred_areas) == 0:
                        preferred_areas = []
                except ValueError:
                    messagebox.showerror("错误", "优先区域格式错误，请使用逗号分隔的数字，例如: 4800, 3800, 2800")
                    return
            
            # 解析票数
            try:
                ticket_count = int(ticket_count_str)
                if ticket_count <= 0:
                    raise ValueError("票数必须大于0")
            except ValueError:
                messagebox.showerror("错误", "票数必须是大于0的整数")
                return
            
            # 获取负面文字（可选）
            negative_text = self.negative_text_entry.get().strip()
            
            # 获取刷新频率（仅步骤4模式）
            refresh_interval = 2  # 默认2秒
            if execution_mode == "step4":
                try:
                    refresh_interval = float(self.refresh_interval_entry.get().strip())
                    if refresh_interval <= 0:
                        raise ValueError("刷新频率必须大于0")
                except ValueError:
                    messagebox.showerror("错误", "刷新频率必须是大于0的数字")
                    return
            
            # 禁用输入框和开始按钮（运行时锁定可编辑项）
            self._lock_inputs_for_running(execution_mode=execution_mode, specific_game=specific_game)
            self.start_button.config(text="从头开始", state=tk.NORMAL)
            self.pause_button.config(state=tk.NORMAL)
            
            # 保存配置
            self.save_config()
            
            # 创建抢票机器人
            # 在步骤4模式下，需要保存原始活动网址用于检测是否被踢回
            if execution_mode == "step4":
                step4_url = self.step4_url_entry.get().strip()
                actual_base_url = step4_url
                # 保存原始活动网址（用于检测是否被踢回）
                self.original_activity_url = base_url  # 保存活动网址
            else:
                actual_base_url = base_url
                self.original_activity_url = None
            
            # 准备 target_date（可能是列表）
            if execution_mode == "full":
                if specific_game:
                    # 特定场次：使用日期列表
                    bot_target_date = target_dates if len(target_dates) > 0 else ""
                else:
                    # 任意场次：不需要日期
                    bot_target_date = ""
            else:
                bot_target_date = ""
            
            self.bot = TicketBot(
                base_url=actual_base_url,
                target_date=bot_target_date,
                preferred_areas=preferred_areas,
                ticket_count=ticket_count,
                ocr_captcha_with_submit=self.ocr_enabled_var.get(),
                ocr_captcha_force_submit=self.ocr_force_retry_var.get(),
                headless=False,
                browser="chrome",
                negative_text=negative_text,
                target_game_name=activity_name if execution_mode == "full" else "",
                specific_game=specific_game if execution_mode == "full" else True
            )
            
            # 设置 GUI 继续事件
            self.bot.gui_continue_event = threading.Event()
            
            # 设置 GUI 回调函数，用于更新界面
            self.bot.gui_callback = self.on_bot_callback
            
            # 保存执行模式和必要参数（用于步骤4模式）
            self.execution_mode = execution_mode
            if execution_mode == "step4":
                self.step4_refresh_interval = refresh_interval
                self.step4_target_dates = target_dates  # 保存日期列表
                self.step4_activity_name = activity_name  # 保存活动名称
                self.step4_specific_game = specific_game  # 保存是否特定场次
            
            # 重定向 print 到日志
            import sys
            self.original_stdout = sys.stdout
            sys.stdout = self
            
            # 在新线程中运行
            self.is_running = True
            if execution_mode == "step4":
                self.bot_thread = threading.Thread(
                    target=self.run_bot_step4_refresh, 
                    args=(refresh_interval,),
                    daemon=True
                )
            else:
                self.bot_thread = threading.Thread(target=self.run_bot, daemon=True)
            self.bot_thread.start()
            
            self.status_label.config(text="运行中...", foreground="green")
            self.log("="*50)
            self.log("开始抢票流程...")
            self.log(f"执行模式: {'完整流程' if execution_mode == 'full' else '从步骤4开始（刷新找票）'}")
            if execution_mode == "full":
                self.log(f"活动网址: {base_url}")
                self.log(f"活动名称: {activity_name}")
                if specific_game:
                    if len(target_dates) > 0:
                        self.log(f"目标日期: {', '.join(target_dates)}")
                else:
                    self.log("场次选择: 任意场次（选择第一个可用）")
            else:
                self.log(f"区域选择页面网址: {self.step4_url_entry.get().strip()}")
            self.log(f"优先区域: {preferred_areas if preferred_areas else '所有区域（排除负面文字）'}")
            self.log(f"票数: {ticket_count}")
            if negative_text:
                self.log(f"排除区域文字: {negative_text}")
            if execution_mode == "step4":
                self.log(f"刷新频率: {refresh_interval} 秒")
            self.log("="*50)
            
        except Exception as e:
            messagebox.showerror("错误", f"启动失败: {str(e)}")
            self.reset_ui()
            
    def write(self, text):
        """重定向 print 输出到日志"""
        if text.strip():
            self.log(text.rstrip())
            
    def flush(self):
        """实现 flush 方法"""
        pass
        
    def run_bot(self):
        """在新线程中运行抢票机器人（完整流程）"""
        try:
            # 运行抢票程序（会循环执行直到成功或手动停止）
            while self.is_running:
                # 检查是否暂停（立即响应）
                if self.bot and not self.bot.pause_event.is_set():
                    self.bot.pause_event.wait()
                
                # 如果浏览器被关闭，需要重新初始化
                if not self.bot.driver:
                    self.log("⚠️ 浏览器已关闭，重新初始化...")
                    self.bot._init_driver()
                    # 重新打开活动页面
                    self.bot.driver.get(self.bot.base_url)
                    self._sleep_with_pause_check(2)
                
                success = self.bot.run()
                if success:
                    self.log("\n🎉 抢票流程完成！")
                    break
                else:
                    # 如果 run() 返回 False，说明某个步骤失败，等待一下后重试
                    if self.is_running:
                        self.log("⚠️ 抢票流程失败，3秒后重新开始...")
                        self._sleep_with_pause_check(3)
        except Exception as e:
            self.log(f"\n❌ 发生错误: {str(e)}")
            import traceback
            self.log(traceback.format_exc())
        finally:
            # 恢复 stdout
            import sys
            sys.stdout = self.original_stdout
            if not self.is_running:
                # 只有在不是"从头开始"的情况下才重置UI
                self.root.after(0, self.reset_ui)
    
    def run_bot_step4_refresh(self, refresh_interval):
        """在新线程中运行步骤4刷新找票模式"""
        try:
            import time
            
            # 先访问区域选择页面（步骤4专用网址）
            self.log("\n[步骤4刷新模式] 访问区域选择页面...")
            self.log(f"网址: {self.bot.base_url}")
            self.bot.driver.get(self.bot.base_url)
            
            # 等待页面加载
            if self.bot._wait_for_page_ready(timeout=10):
                self.log("✅ 页面加载完成")
            else:
                self.log("⚠️ 页面加载超时，继续执行...")
            
            # 等待用户登录（如果需要）
            self.log("\n⚠️  如果页面需要登录，请在浏览器中完成登录")
            self.log("    登录完成后，请在 GUI 界面点击「继续」按钮...")
            self.bot._wait_for_continue("登录完成后继续...")
            
            # 不断刷新页面找票
            attempt_count = 0
            while self.is_running:
                # 检查是否暂停（立即响应）
                if not self.bot.pause_event.is_set():
                    self.bot.pause_event.wait()
                
                attempt_count += 1
                self.log(f"\n{'='*50}")
                self.log(f"第 {attempt_count} 次尝试找票...")
                self.log(f"{'='*50}")
                
                # 检查当前URL，如果被踢回抢票网址，从步骤1重新开始
                current_url = self.bot.driver.current_url
                if self.original_activity_url and "/activity/game/" in current_url:
                    self.log(f"\n⚠️ 检测到页面被踢回抢票网址: {current_url}")
                    self.log("⚠️ 从步骤1重新开始流程...")
                    
                    # 更新 bot 的 base_url 为原始活动网址
                    self.bot.base_url = self.original_activity_url
                    self.bot.target_date = self.step4_target_dates if self.step4_specific_game else ""
                    self.bot.target_game_name = self.step4_activity_name
                    self.bot.specific_game = self.step4_specific_game
                    
                    # 从步骤1开始重新执行
                    if not self.bot.step1_find_buy_ticket_button():
                        self.log("❌ 步骤1失败，等待后重试...")
                        self._sleep_with_pause_check(refresh_interval)
                        continue
                    
                    if not self.bot.step2_click_buy_ticket_and_get_list():
                        self.log("❌ 步骤2失败，等待后重试...")
                        self._sleep_with_pause_check(refresh_interval)
                        continue
                    
                    if not self.bot.step3_find_and_click_target_date():
                        self.log("❌ 步骤3失败，等待后重试...")
                        self._sleep_with_pause_check(refresh_interval)
                        continue
                    
                    self.log("✅ 已重新完成步骤1-3，继续步骤4...")
                
                # 刷新页面
                self.log(f"刷新页面...")
                self.bot.driver.refresh()
                self._sleep_with_pause_check(1)  # 等待页面刷新
                
                # 执行步骤4：选择区域
                if self.bot.step4_select_area():
                    self.log("✅ 找到空位并成功选择！")
                    # 继续执行步骤5
                    if self.bot.step5_select_ticket_count_and_submit():
                        self.log("✅ 所有步骤完成！")
                        break
                    else:
                        self.log("⚠️ 步骤5失败，继续刷新找票...")
                else:
                    self.log("⚠️ 未找到空位，等待后继续刷新...")
                
                # 等待指定时间后继续刷新（可中断）
                if self.is_running:
                    self.log(f"等待 {refresh_interval} 秒后继续刷新...")
                    self._sleep_with_pause_check(refresh_interval)
            
            if not self.is_running:
                self.log("\n🛑 用户停止程序")
                
        except Exception as e:
            self.log(f"\n❌ 发生错误: {str(e)}")
            import traceback
            self.log(traceback.format_exc())
        finally:
            # 恢复 stdout
            import sys
            sys.stdout = self.original_stdout
            self.is_running = False
            self.root.after(0, self.reset_ui)
            
    def _sleep_with_pause_check(self, seconds: float):
        """
        可中断的 sleep，如果暂停则等待恢复（GUI 版本）
        
        Args:
            seconds: 要等待的秒数
        """
        if not self.bot:
            import time
            time.sleep(seconds)
            return
        
        elapsed = 0.0
        check_interval = 0.1  # 每 0.1 秒检查一次暂停状态
        
        while elapsed < seconds:
            # 检查是否暂停
            if not self.bot.pause_event.is_set():
                # 已暂停，等待恢复
                self.bot.pause_event.wait()
            
            # 计算剩余时间
            remaining = seconds - elapsed
            sleep_time = min(check_interval, remaining)
            import time
            time.sleep(sleep_time)
            elapsed += sleep_time
    
    def pause_bot(self):
        """暂停/继续抢票（第二个按钮的统一入口）"""
        if not self.bot:
            return
        
        # 如果程序未运行，不处理
        if not self.is_running:
            return
        
        # 1) 优先处理「等待用户操作」场景
        # 此时按钮文字已经被设置为「继续」，语义是「继续下一步」
        if self.is_waiting:
            # 在使用者按下「继续」前，先把最新 GUI 設定套用到 bot
            self._apply_settings_to_bot()
            # 儲存當下輸入的設定
            self.save_config()
            # 通知 Bot：用户已点击「继续」
            if hasattr(self.bot, 'gui_continue_event') and self.bot.gui_continue_event:
                self.bot.gui_continue_event.set()
                self.log("✅ 已点击继续")
            
            # 恢复等待标记，由 Bot 在 _wait_for_continue 里同步恢复按钮文字
            self.is_waiting = False
            # 用户已经决定继续执行，重新锁定输入框
            if self.is_running:
                self._lock_inputs_for_running()
            return
        
        # 2) 正常的暂停 / 继续 切换
        if not self.bot.pause_event.is_set():
            # 继续：恢复暂停状态
            # 在恢復前先同步最新設定
            self._apply_settings_to_bot()
            # 儲存當下輸入的設定
            self.save_config()
            self.bot.pause_event.set()
            self.pause_button.config(text="暂停")
            self.status_label.config(text="运行中...", foreground="green")
            self.log("\n▶️ 程序已继续")
            # 继续执行时，锁定输入框
            if self.is_running:
                self._lock_inputs_for_running()
        else:
            # 暂停：暂停程序
            self.bot.pause_event.clear()
            self.pause_button.config(text="继续")
            self.status_label.config(text="已暂停", foreground="orange")
            self.log("\n⏸️ 程序已暂停（点击「继续」按钮恢复）")
            
    def reset_settings(self):
        """
        重新设定参数：
        - 如果程序正在运行：只重新启用/重置输入框，不停止当前抢票流程
        - 如果程序未运行：完全重置 UI 状态
        """
        if self.is_running:
            # 程序运行中：允许用户修改参数，这些参数会在下一次「开始抢票/从头开始」时生效
            self.url_entry.config(state=tk.NORMAL)
            self.activity_name_entry.config(state=tk.NORMAL)
            # 场次模式单选按钮与日期输入
            self.any_game_radio.config(state=tk.NORMAL)
            self.specific_game_radio.config(state=tk.NORMAL)
            for date_item in self.date_entries:
                date_item['entry'].config(state=tk.NORMAL)
            self.add_date_button.config(state=tk.NORMAL)
            self.remove_date_button.config(state=tk.NORMAL)
            # 区域、票数、排除文字等
            self.areas_entry.config(state=tk.NORMAL)
            self.select_all_checkbox.config(state=tk.NORMAL)
            self.ticket_count_entry.config(state=tk.NORMAL)
            self.negative_text_entry.config(state=tk.NORMAL)
            # 步骤4相关设置
            self.step4_url_entry.config(state=tk.NORMAL)
            self.refresh_interval_entry.config(state=tk.NORMAL)
            # 执行模式（完整流程 / 从步骤4开始）
            self.full_mode_radio.config(state=tk.NORMAL)
            self.step4_mode_radio.config(state=tk.NORMAL)
            # OCR 设置
            self.ocr_enabled_check.config(state=tk.NORMAL)
            self.ocr_force_retry_check.config(state=tk.NORMAL)
            
            self.log("\n✅ 已重新启用输入框，你可以修改参数，新参数会在下次重新开始抢票时生效（当前流程不会被停止）")
        else:
            # 程序未运行：完全重置 UI
            self.reset_ui()
            self.log("✅ 所有输入框已重新启用，可以重新设定参数")
            
    def reset_ui(self):
        """重置界面状态"""
        self.url_entry.config(state=tk.NORMAL)
        self.activity_name_entry.config(state=tk.NORMAL)
        self.any_game_radio.config(state=tk.NORMAL)
        self.specific_game_radio.config(state=tk.NORMAL)
        for date_item in self.date_entries:
            date_item['entry'].config(state=tk.NORMAL)
        self.add_date_button.config(state=tk.NORMAL)
        self.remove_date_button.config(state=tk.NORMAL)
        self.areas_entry.config(state=tk.NORMAL)
        self.select_all_checkbox.config(state=tk.NORMAL)
        self.ticket_count_entry.config(state=tk.NORMAL)
        self.negative_text_entry.config(state=tk.NORMAL)
        self.step4_url_entry.config(state=tk.NORMAL)
        self.refresh_interval_entry.config(state=tk.NORMAL)
        self.ocr_enabled_check.config(state=tk.NORMAL)
        self.ocr_force_retry_check.config(state=tk.NORMAL)
        self.start_button.config(text="开始抢票", state=tk.NORMAL)
        self.pause_button.config(state=tk.DISABLED, text="暂停")
        
        # 恢复单选按钮
        self.full_mode_radio.config(state=tk.NORMAL)
        self.step4_mode_radio.config(state=tk.NORMAL)
        
        if not self.is_running:
            self.status_label.config(text="未运行", foreground="gray")
    
    def _apply_settings_to_bot(self):
        """
        将當前 GUI 上的設定同步到已存在的 TicketBot 實例。
        不做嚴格驗證，解析失敗時保留原本的 bot 設定。
        """
        if not self.bot:
            return
        try:
            # 基本參數
            base_url = self.url_entry.get().strip()
            if base_url:
                self.bot.base_url = base_url
            
            activity_name = self.activity_name_entry.get().strip()
            execution_mode = self.execution_mode_var.get()
            game_selection = self.game_selection_var.get()
            specific_game = (game_selection == "specific")
            
            # 目標場次名稱與日期僅在完整流程下使用
            if execution_mode == "full":
                self.bot.target_game_name = activity_name if activity_name else ""
                self.bot.specific_game = specific_game
                
                # 日期列表
                if specific_game:
                    target_dates = []
                    for date_item in self.date_entries:
                        date_value = date_item['entry'].get().strip()
                        if date_value:
                            target_dates.append(date_value)
                    # 允許為空時保持舊值，不強制報錯
                    if target_dates:
                        # TicketBot 支援 list 或 str，這裡直接給 list
                        self.bot.target_date = target_dates
                else:
                    self.bot.target_date = ""
            else:
                # 步驟4刷新模式不依賴 target_date / target_game_name
                self.bot.target_date = ""
                # original_activity_url / base_url 已在 start_bot 中處理
            
            # 區域設定
            areas_str = self.areas_entry.get().strip()
            if self.select_all_areas_var.get() or not areas_str:
                preferred_areas = []
            else:
                preferred_areas = []
                for x in areas_str.split(','):
                    x = x.strip()
                    if not x:
                        continue
                    try:
                        preferred_areas.append(int(x))
                    except ValueError:
                        # 單個值解析失敗就忽略，不覆蓋原本設定
                        preferred_areas = None
                        break
            if preferred_areas is not None:
                self.bot.preferred_areas = preferred_areas
            
            # 票數
            ticket_count_str = self.ticket_count_entry.get().strip()
            try:
                ticket_count = int(ticket_count_str)
                if ticket_count > 0:
                    self.bot.ticket_count = ticket_count
            except ValueError:
                pass  # 保留原值
            
            # 排除文字
            negative_text = self.negative_text_entry.get().strip()
            self.bot.negative_text = negative_text
            
            # OCR 相關
            self.bot.ocr_captcha_with_submit = self.ocr_enabled_var.get()
            self.bot.ocr_captcha_force_submit = self.ocr_force_retry_var.get()
        except Exception as e:
            self.log(f"⚠️ 同步 GUI 設定到 Bot 失敗: {str(e)}")
    
    def _lock_inputs_for_running(self, execution_mode: str = None, specific_game: bool = None):
        """
        在程序运行时锁定（禁用）所有会影响抢票流程的输入控件。
        可选参数 execution_mode / specific_game 用于在 start_bot 中复用，
        如果未传入则从当前 GUI 状态推断。
        """
        # 推断当前执行模式与场次模式
        if execution_mode is None:
            execution_mode = self.execution_mode_var.get()
        if specific_game is None:
            game_selection = self.game_selection_var.get()
            specific_game = (game_selection == "specific")

        # 基本输入
        self.url_entry.config(state=tk.DISABLED)
        self.activity_name_entry.config(state=tk.DISABLED)

        # 场次相关
        if execution_mode == "full":
            self.any_game_radio.config(state=tk.DISABLED)
            self.specific_game_radio.config(state=tk.DISABLED)
            if specific_game:
                for date_item in self.date_entries:
                    date_item['entry'].config(state=tk.DISABLED)
                self.add_date_button.config(state=tk.DISABLED)
                self.remove_date_button.config(state=tk.DISABLED)

        # 区域、票数、排除文字等
        self.areas_entry.config(state=tk.DISABLED)
        self.select_all_checkbox.config(state=tk.DISABLED)
        self.ticket_count_entry.config(state=tk.DISABLED)
        self.negative_text_entry.config(state=tk.DISABLED)

        # 执行模式单选按钮
        self.full_mode_radio.config(state=tk.DISABLED)
        self.step4_mode_radio.config(state=tk.DISABLED)

        # 步骤4相关（仅步骤4模式下需要锁定）
        if execution_mode == "step4":
            self.step4_url_entry.config(state=tk.DISABLED)
            self.refresh_interval_entry.config(state=tk.DISABLED)
        
        # OCR 设置在运行中也锁定，避免中途修改導致行為不一致
        self.ocr_enabled_check.config(state=tk.DISABLED)
        self.ocr_force_retry_check.config(state=tk.DISABLED)
            
    def save_config(self):
        """保存当前配置到文件"""
        try:
            config = {
                "url": self.url_entry.get().strip(),
                "activity_name": self.activity_name_entry.get().strip(),
                "game_selection": self.game_selection_var.get(),
                "dates": [date_item['entry'].get().strip() for date_item in self.date_entries if date_item['entry'].get().strip()],
                "areas": self.areas_entry.get().strip(),
                "select_all_areas": self.select_all_areas_var.get(),
                "ticket_count": self.ticket_count_entry.get().strip(),
                "negative_text": self.negative_text_entry.get().strip(),
                "execution_mode": self.execution_mode_var.get(),
                "step4_url": self.step4_url_entry.get().strip(),
                "refresh_interval": self.refresh_interval_entry.get().strip(),
                "ocr_enabled": self.ocr_enabled_var.get(),
                "ocr_force_retry": self.ocr_force_retry_var.get()
            }
            
            with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"保存配置失败: {str(e)}")
    
    def load_config(self):
        """从文件加载配置"""
        try:
            if not CONFIG_FILE.exists():
                return
            
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                config = json.load(f)
            
            # 加载配置到界面
            if "url" in config:
                self.url_entry.delete(0, tk.END)
                self.url_entry.insert(0, config.get("url", ""))
            
            if "activity_name" in config:
                self.activity_name_entry.delete(0, tk.END)
                self.activity_name_entry.insert(0, config.get("activity_name", ""))
            
            if "game_selection" in config:
                self.game_selection_var.set(config.get("game_selection", "any"))
                self.toggle_game_selection()  # 更新界面显示
            
            if "dates" in config:
                dates = config.get("dates", [])
                # 清空现有日期输入框
                while len(self.date_entries) > 1:
                    self.remove_date_entry()
                # 加载日期
                if dates:
                    for i, date in enumerate(dates):
                        if i == 0:
                            self.date_entries[0]['entry'].delete(0, tk.END)
                            self.date_entries[0]['entry'].insert(0, date)
                        else:
                            self.add_date_entry()
                            self.date_entries[-1]['entry'].insert(0, date)
            
            if "areas" in config:
                self.areas_entry.delete(0, tk.END)
                self.areas_entry.insert(0, config.get("areas", ""))
            
            if "select_all_areas" in config:
                self.select_all_areas_var.set(config.get("select_all_areas", True))
                self.toggle_areas_entry()
            
            if "ticket_count" in config:
                self.ticket_count_entry.delete(0, tk.END)
                self.ticket_count_entry.insert(0, config.get("ticket_count", "2"))
            
            if "negative_text" in config:
                self.negative_text_entry.delete(0, tk.END)
                self.negative_text_entry.insert(0, config.get("negative_text", ""))
            
            if "execution_mode" in config:
                self.execution_mode_var.set(config.get("execution_mode", "full"))
                self.on_mode_change()  # 更新界面显示
            
            if "step4_url" in config:
                self.step4_url_entry.delete(0, tk.END)
                self.step4_url_entry.insert(0, config.get("step4_url", ""))
            
            if "refresh_interval" in config:
                self.refresh_interval_entry.delete(0, tk.END)
                self.refresh_interval_entry.insert(0, config.get("refresh_interval", "2"))
            
            if "ocr_enabled" in config:
                self.ocr_enabled_var.set(config.get("ocr_enabled", False))
            if "ocr_force_retry" in config:
                self.ocr_force_retry_var.set(config.get("ocr_force_retry", True))
                
        except Exception as e:
            print(f"加载配置失败: {str(e)}")
    
    def on_bot_callback(self, action, data):
        """Bot 回调函数，用于更新GUI界面"""
        if action == 'update_step4_url':
            # 在主线程中更新GUI
            self.root.after(0, lambda: self._update_step4_url(data))
        elif action == 'set_waiting_state':
            # 设置等待状态：当程序等待用户操作时，按钮显示「继续」
            self.root.after(0, lambda: self._set_waiting_state(data))
        elif action == 'update_step4_links':
            # 更新可用的 Find tickets 連結列表
            self.root.after(0, lambda: self._update_step4_links(data))
    
    def _update_step4_url(self, url):
        """更新步骤4 URL输入框（在主线程中调用）"""
        try:
            if url:
                self.step4_url_entry.config(state=tk.NORMAL)
                self.step4_url_entry.delete(0, tk.END)
                self.step4_url_entry.insert(0, url)
                # 如果程序正在运行，保持输入框可用；否则禁用
                if not self.is_running:
                    self.step4_url_entry.config(state=tk.DISABLED)
                self.log(f"✅ 已自动保存区域选择页面URL: {url}")
        except Exception as e:
            self.log(f"⚠️ 更新步骤4 URL失败: {str(e)}")
    
    def _update_step4_links(self, links):
        """更新可用的 Find tickets 連結列表（在主线程中调用）"""
        try:
            # 保存最新列表
            self.step4_links = links or []
            
            # 清空列表框
            self.step4_links_listbox.delete(0, tk.END)
            
            # 填入新的資料
            for item in self.step4_links:
                time_text = item.get("time", "")
                name_text = item.get("name", "")
                url = item.get("url", "")
                display = f"{time_text} | {name_text} | {url}"
                self.step4_links_listbox.insert(tk.END, display)
            
            if self.step4_links:
                self.log(f"✅ 已接收 {len(self.step4_links)} 个 Find tickets 連結，可在刷新找票模式下使用")
        except Exception as e:
            self.log(f"⚠️ 更新 Find tickets 連結失败: {str(e)}")
    
    def _set_waiting_state(self, is_waiting):
        """设置等待状态（在主线程中调用）"""
        try:
            # 记录当前是否处于等待用户操作状态
            self.is_waiting = bool(is_waiting)
            
            if is_waiting:
                # 程序等待用户操作，按钮显示「继续」
                self.pause_button.config(text="继续")
                self.status_label.config(text="等待操作...", foreground="blue")
            else:
                # 恢复正常状态，按钮显示「暂停」
                # 仅在程序正在运行且未处于暂停状态时恢复为「暂停」
                if self.is_running and self.bot and self.bot.pause_event.is_set():
                    self.pause_button.config(text="暂停")
                    self.status_label.config(text="运行中...", foreground="green")
        except Exception as e:
            self.log(f"⚠️ 更新等待状态失败: {str(e)}")
    
    def on_step4_link_double_click(self, event):
        """雙擊列表中的 Find tickets 連結，套用到上方步驟4網址輸入框"""
        try:
            selection = self.step4_links_listbox.curselection()
            if not selection:
                return
            index = selection[0]
            if 0 <= index < len(self.step4_links):
                url = self.step4_links[index].get("url", "")
                if url:
                    self.step4_url_entry.config(state=tk.NORMAL)
                    self.step4_url_entry.delete(0, tk.END)
                    self.step4_url_entry.insert(0, url)
                    # 如果程式未運行，仍照原本邏輯在 reset_ui 時再鎖定
                    if not self.is_running:
                        self.step4_url_entry.config(state=tk.DISABLED)
                    self.log(f"✅ 已選擇 Find tickets 連結並套用到步骤4网址: {url}")
        except Exception as e:
            self.log(f"⚠️ 套用 Find tickets 連結失败: {str(e)}")
    
    def on_closing(self):
        """关闭窗口时的处理"""
        # 保存配置
        self.save_config()
        
        if self.is_running:
            if messagebox.askyesno("确认", "抢票程序正在运行，确定要关闭吗？浏览器将保持打开状态。"):
                self.is_running = False
                self.root.destroy()
        else:
            self.root.destroy()


def main():
    root = tk.Tk()
    app = TicketBotGUI(root)
    root.protocol("WM_DELETE_WINDOW", app.on_closing)
    root.mainloop()


if __name__ == "__main__":
    main()
