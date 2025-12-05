#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
搶票機器人圖形介面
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
        self.root.title("搶票機器人")
        self.root.geometry("700x600")
        
        self.bot = None
        self.bot_thread = None
        self.is_running = False
        # 标记当前是否处于「等待用户操作」状态（例如等待点击「继续」）
        self.is_waiting = False
        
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
        
        # 1. 搶票網址
        ttk.Label(main_frame, text="搶票網址:").grid(row=0, column=0, sticky=tk.W, pady=5)
        self.url_entry = ttk.Entry(main_frame, width=60)
        self.url_entry.grid(row=0, column=1, sticky=(tk.W, tk.E), pady=5, padx=5)
        self.url_entry.insert(0, "https://tixcraft.com/activity/detail/26_twice")
        
        # 2. 活動名稱
        ttk.Label(main_frame, text="活動名稱:").grid(row=1, column=0, sticky=tk.W, pady=5)
        self.activity_name_entry = ttk.Entry(main_frame, width=60)
        self.activity_name_entry.grid(row=1, column=1, sticky=(tk.W, tk.E), pady=5, padx=5)
        # 绑定 KeyRelease 事件，在粘贴后检查并清理重复内容
        self.activity_name_entry.bind('<KeyRelease>', self._check_duplicate_activity_name)
        self.activity_name_entry.bind('<ButtonRelease>', self._check_duplicate_activity_name)
        ttk.Label(main_frame, text="例如: TWICE＜THIS IS FOR＞WORLD TOUR IN TAIPEI", 
                 font=("Arial", 8), foreground="gray").grid(row=2, column=1, sticky=tk.W, padx=5)
        

        ttk.Label(main_frame, text="票數:").grid(row=3, column=0, sticky=tk.W, pady=5)
        self.ticket_count_entry = ttk.Entry(main_frame, width=60)
        self.ticket_count_entry.grid(row=3, column=1, sticky=(tk.W, tk.E), pady=5, padx=5)
        self.ticket_count_entry.insert(0, "2")
        

        # 進階設定切換按鈕（預設收合）
        self.advanced_visible = True  # 先設為 True，稍後呼叫 toggle_advanced_settings() 會收合
        self.advanced_toggle_button = ttk.Button(
            main_frame,
            text="顯示進階設定 ▸",
            command=self.toggle_advanced_settings
        )
        self.advanced_toggle_button.grid(row=4, column=0, sticky=tk.W, pady=5)
        
        # 3. 場次選擇
        self.game_select_label = ttk.Label(main_frame, text="場次選擇:")
        self.game_select_label.grid(row=5, column=0, sticky=tk.W, pady=5)
        game_select_frame = ttk.Frame(main_frame)
        game_select_frame.grid(row=5, column=1, sticky=tk.W, padx=5)
        
        self.game_selection_var = tk.StringVar(value="any")
        self.any_game_radio = ttk.Radiobutton(
            game_select_frame,
            text="任意場次",
            variable=self.game_selection_var,
            value="any",
            command=self.toggle_game_selection
        )
        self.any_game_radio.pack(side=tk.LEFT, padx=5)
        
        self.specific_game_radio = ttk.Radiobutton(
            game_select_frame,
            text="特定場次",
            variable=self.game_selection_var,
            value="specific",
            command=self.toggle_game_selection
        )
        self.specific_game_radio.pack(side=tk.LEFT, padx=5)
        
        # 4. 日期輸入區域（僅特定場次模式顯示）
        self.date_frame = ttk.Frame(main_frame)
        self.date_frame.grid(row=6, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=5, padx=5)
        self.date_frame.columnconfigure(1, weight=1)
        self.date_frame.grid_remove()  # 默认隐藏
        
        ttk.Label(self.date_frame, text="日期列表:").grid(row=0, column=0, sticky=tk.W, padx=5)
        
        # 日期輸入框容器（可捲動）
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
        
        # 日期輸入框列表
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
        
        # 5. 優先區域（價位）
        self.areas_label = ttk.Label(main_frame, text="優先區域（價位）:")
        self.areas_label.grid(row=7, column=0, sticky=tk.W, pady=5)
        areas_frame = ttk.Frame(main_frame)
        areas_frame.grid(row=7, column=1, sticky=(tk.W, tk.E), pady=5, padx=5)
        areas_frame.columnconfigure(1, weight=1)
        
        self.select_all_areas_var = tk.BooleanVar(value=True)  # 預設勾選
        self.select_all_checkbox = ttk.Checkbutton(
            areas_frame, 
            text="選擇所有區域（排除負面文字）", 
            variable=self.select_all_areas_var,
            command=self.toggle_areas_entry
        )
        self.select_all_checkbox.grid(row=0, column=0, sticky=tk.W, padx=(0, 10))
        
        self.areas_entry = ttk.Entry(areas_frame, width=50)
        self.areas_entry.grid(row=0, column=1, sticky=(tk.W, tk.E), padx=5)
        self.areas_entry.insert(0, "4800, 3800, 2800, 1800, 6800")
        
        # 初始化时调用一次，确保界面状态正确（在 areas_entry 创建之后）
        self.toggle_areas_entry()
        
        self.areas_hint_label1 = ttk.Label(
            main_frame,
            text="留空或勾選「選擇所有區域」= 選擇所有區域（排除負面文字）",
            font=("Arial", 8),
            foreground="gray"
        )
        self.areas_hint_label1.grid(row=8, column=1, sticky=tk.W, padx=5)
        self.areas_hint_label2 = ttk.Label(
            main_frame,
            text="否則用逗號分隔價位，例如: 4800, 3800, 2800",
            font=("Arial", 8),
            foreground="gray"
        )
        self.areas_hint_label2.grid(row=9, column=1, sticky=tk.W, padx=5)
        
        # 7. 負面文字（排除區域）
        self.negative_label = ttk.Label(main_frame, text="排除區域文字:")
        self.negative_label.grid(row=10, column=0, sticky=tk.W, pady=5)
        self.negative_text_entry = ttk.Entry(main_frame, width=60)
        self.negative_text_entry.grid(row=10, column=1, sticky=(tk.W, tk.E), pady=5, padx=5)
        self.negative_text_entry.insert(0, "")
        self.negative_hint_label = ttk.Label(
            main_frame,
            text="如果區域文字包含以下任一文字則跳過，可用逗號分隔多個關鍵字（留空則不排除）",
            font=("Arial", 8),
            foreground="gray"
        )
        self.negative_hint_label.grid(row=11, column=1, sticky=tk.W, padx=5)
        
        # 8. OCR 驗證碼設定
        self.ocr_label = ttk.Label(main_frame, text="驗證碼偵測:")
        self.ocr_label.grid(row=12, column=0, sticky=tk.W, pady=5)
        ocr_frame = ttk.Frame(main_frame)
        ocr_frame.grid(row=12, column=1, sticky=tk.W, padx=5)
        
        self.ocr_enabled_var = tk.BooleanVar(value=False)
        self.ocr_force_retry_var = tk.BooleanVar(value=True)
        
        self.ocr_enabled_check = ttk.Checkbutton(
            ocr_frame,
            text="啟用 OCR 自動偵測",
            variable=self.ocr_enabled_var
        )
        self.ocr_enabled_check.pack(side=tk.LEFT, padx=(0, 10))
        
        self.ocr_force_retry_check = ttk.Checkbutton(
            ocr_frame,
            text="驗證碼錯誤時自動換圖重試",
            variable=self.ocr_force_retry_var
        )
        self.ocr_force_retry_check.pack(side=tk.LEFT)
        
        # 將需要收合的進階元件集中管理（不含日期區塊，這些由各自邏輯控制）
        self.advanced_widgets = [
            self.game_select_label,
            game_select_frame,
            self.areas_label,
            areas_frame,
            self.areas_hint_label1,
            self.areas_hint_label2,
            self.negative_label,
            self.negative_text_entry,
            self.negative_hint_label,
            self.ocr_label,
            ocr_frame,
        ]
        # 初始化時預設收合進階設定
        self.toggle_advanced_settings()
        
        # 12. 控制按鈕框架
        button_frame = ttk.Frame(main_frame)
        button_frame.grid(row=16, column=0, columnspan=3, pady=20)
        
        # 第一個按鈕：開始搶票／從頭開始
        self.start_button = ttk.Button(button_frame, text="開始搶票", 
                                       command=self.start_bot, width=10)
        self.start_button.pack(side=tk.LEFT, padx=5)
        
        # 第二個按鈕：暫停／繼續
        self.pause_button = ttk.Button(button_frame, text="暫停", 
                                       command=self.pause_bot, width=10, state=tk.DISABLED)
        self.pause_button.pack(side=tk.LEFT, padx=5)
        
        # 第三個按鈕：重新設定
        self.reset_button = ttk.Button(button_frame, text="重新設定", 
                                      command=self.reset_settings, width=10)
        self.reset_button.pack(side=tk.LEFT, padx=5)
        
        # 13. 狀態顯示
        ttk.Label(main_frame, text="執行狀態:").grid(row=17, column=0, sticky=tk.W, pady=5)
        self.status_label = ttk.Label(main_frame, text="未執行", foreground="gray")
        self.status_label.grid(row=17, column=1, sticky=tk.W, padx=5)
        
        # 14. 日誌輸出區域（高度縮減為原本的一半，並允許複製文字）
        ttk.Label(main_frame, text="執行日誌:").grid(row=18, column=0, sticky=(tk.W, tk.N), pady=5)
        self.log_text = scrolledtext.ScrolledText(
            main_frame,
            width=80,
            height=10,  # 原本是 20，縮減為一半
            wrap=tk.WORD
        )
        self.log_text.grid(row=18, column=1, sticky=(tk.W, tk.E, tk.N, tk.S), pady=5, padx=5)
        main_frame.rowconfigure(18, weight=1)
    
    def _bind_shortcuts(self):
        """綁定常用快捷鍵（如 Cmd/Ctrl + A 全選）"""
        # 在整個視窗層級綁定 Cmd/Ctrl + A，根據當前焦點控件類型決定是否全選
        for seq in ("<Command-a>", "<Command-A>", "<Control-a>", "<Control-A>"):
            self.root.bind_all(seq, self._on_select_all)
    
    def _on_select_all(self, event):
        """在當前焦點控件中執行全選（支援 Entry / Text / ScrolledText）"""
        widget = event.widget
        try:
            if isinstance(widget, tk.Entry):
                widget.select_range(0, tk.END)
                widget.icursor(tk.END)
            elif isinstance(widget, tk.Text):
                widget.tag_add("sel", "1.0", "end-1c")
                widget.mark_set("insert", "end-1c")
            else:
                # 其他控件不處理，交給預設行為
                return
        except Exception:
            return
        return "break"
        
    def _check_duplicate_activity_name(self, event=None):
        """檢查並清理活動名稱輸入框中的重複內容"""
        try:
            # 檢查輸入框是否存在且可用
            if not hasattr(self, 'activity_name_entry') or not self.activity_name_entry.winfo_exists():
                return
                
            current_text = self.activity_name_entry.get()
            if not current_text:
                return
            
            # 檢查是否有重複的內容（內容被複製了兩次）
            # 如果文字長度是偶數，且前半部分和後半部分相同
            text_length = len(current_text)
            if text_length > 0 and text_length % 2 == 0:
                half_length = text_length // 2
                first_half = current_text[:half_length]
                second_half = current_text[half_length:]
                
                # 如果前後兩部分完全相同，說明是重複貼上
                if first_half == second_half:
                    # 只保留一半
                    self.activity_name_entry.delete(0, tk.END)
                    self.activity_name_entry.insert(0, first_half)
                    return
            
            # 檢查是否有其他形式的重複（例如：ABCABC 模式）
            # 嘗試找到最短的重複模式
            for pattern_len in range(1, text_length // 2 + 1):
                pattern = current_text[:pattern_len]
                # 檢查文字是否由這個模式重複組成
                repeats = text_length // pattern_len
                if repeats > 1 and pattern * repeats == current_text:
                    # 找到重複模式，只保留一份
                    self.activity_name_entry.delete(0, tk.END)
                    self.activity_name_entry.insert(0, pattern)
                    return
                    
        except (tk.TclError, AttributeError, Exception):
            # 忽略任何錯誤，不影響正常輸入
            pass
    
    def toggle_game_selection(self):
        """切換場次選擇模式"""
        if self.game_selection_var.get() == "specific" and getattr(self, "advanced_visible", True):
            # 特定場次：顯示日期輸入區域（僅在進階設定展開時顯示）
            self.date_frame.grid()
        else:
            # 任意場次或進階設定收合：隱藏日期輸入區域
            self.date_frame.grid_remove()
    
    def add_date_entry(self):
        """新增一個日期輸入框"""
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
        
        # 更新捲動區域
        self.date_canvas.update_idletasks()
        self.date_canvas.configure(scrollregion=self.date_canvas.bbox("all"))
    
    def remove_date_entry(self):
        """刪除最後一個日期輸入框"""
        if len(self.date_entries) > 1:
            last_entry = self.date_entries.pop()
            last_entry['frame'].destroy()
            # 更新捲動區域
            self.date_canvas.update_idletasks()
            self.date_canvas.configure(scrollregion=self.date_canvas.bbox("all"))
        else:
            messagebox.showwarning("警告", "至少需要保留一個日期輸入框")
    
    def toggle_advanced_settings(self):
        """顯示／隱藏進階設定區塊"""
        # 切換狀態
        self.advanced_visible = not getattr(self, "advanced_visible", True)
        
        if self.advanced_visible:
            # 顯示所有進階元件
            for widget in getattr(self, "advanced_widgets", []):
                widget.grid()
            # 根據現有模式決定是否顯示日期區塊
            self.toggle_game_selection()
            if hasattr(self, "advanced_toggle_button"):
                self.advanced_toggle_button.config(text="隱藏進階設置 ▲")
        else:
            # 收合：隱藏所有進階元件
            for widget in getattr(self, "advanced_widgets", []):
                widget.grid_remove()
            # 日期區塊一併隱藏
            self.date_frame.grid_remove()
            if hasattr(self, "advanced_toggle_button"):
                self.advanced_toggle_button.config(text="顯示進階設置 ▸")
    
    def toggle_areas_entry(self):
        """切換區域輸入框的啟用／停用狀態"""
        if self.select_all_areas_var.get():
            self.areas_entry.config(state=tk.DISABLED)
            self.areas_entry.delete(0, tk.END)
        else:
            self.areas_entry.config(state=tk.NORMAL)
            if not self.areas_entry.get():
                self.areas_entry.insert(0, "4800, 3800, 2800, 1800, 6800")
    
    def log(self, message):
        """新增日誌訊息"""
        self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)
        self.root.update_idletasks()
        
    def start_bot(self):
        """開始搶票或從頭開始"""
        # 如果程式正在執行，點擊「從頭開始」按鈕會使用「最新 GUI 設定」重新執行流程
        if self.is_running:
            # 先把最新設定套用到現有 bot
            if self.bot:
                self._apply_settings_to_bot()
                # 按下「從頭開始」也要儲存當前設定
                self.save_config()
            
            # 如果瀏覽器已開啟，直接導覽到新的活動頁面並從步驟1開始
            if self.bot and self.bot.driver:
                try:
                    base_url = self.url_entry.get().strip()
                    if base_url:
                        self.log("\n" + "="*50)
                        self.log("🔄 從頭開始：使用最新設定重新導覽到活動頁面...")
                        self.log(f"網址: {base_url}")
                        # 更新 bot 的 base_url
                        self.bot.base_url = base_url
                        # 導覽到活動頁面
                        self.bot.driver.get(base_url)
                        # 等待頁面載入
                        import time
                        time.sleep(2)
                        self.log("✅ 已重新導覽到活動頁面，從步驟1開始...")
                        self.log("="*50)
                        # 設定旗標，讓 run_bot 從步驟1開始，並使用已更新的設定
                        self.bot.restart_from_step1 = True
                        # 啟動新的執行緒來跑 bot（使用同一個 bot 實例，但已更新設定）
                        self.bot_thread = threading.Thread(target=self.run_bot, daemon=True)
                        self.bot_thread.start()
                        return
                except Exception as e:
                    self.log(f"⚠️ 重新導覽失敗: {str(e)}")
            
            # 如果瀏覽器未開啟或導覽失敗，停止目前程式並重新啟動一個新的 bot
            self.is_running = False
            # 不主動關閉現有瀏覽器，讓使用者自行處理
            # 重設 UI，再按正常啟動流程建立新 bot
            self.reset_ui()
            self.is_running = True
            self.start_button.config(text="從頭開始", state=tk.NORMAL)
        else:
            # 正常首次啟動
            self.is_running = True
        
        # 取得輸入參數
        try:
            base_url = self.url_entry.get().strip()
            activity_name = self.activity_name_entry.get().strip()
            game_selection = self.game_selection_var.get()  # "any" 或 "specific"
            specific_game = (game_selection == "specific")
            
            # 取得日期列表（僅特定場次模式）
            target_dates = []
            if specific_game:
                for date_item in self.date_entries:
                    date_value = date_item['entry'].get().strip()
                    if date_value:
                        target_dates.append(date_value)
                if len(target_dates) == 0:
                    messagebox.showerror("錯誤", "特定場次模式下，請至少填寫一個日期")
                    return
            
            areas_str = self.areas_entry.get().strip()
            ticket_count_str = self.ticket_count_entry.get().strip()
            
            # 驗證輸入（僅完整流程）
            if not base_url:
                messagebox.showerror("錯誤", "請輸入搶票網址")
                return
            if not activity_name:
                messagebox.showerror("錯誤", "請輸入活動名稱")
                return
            if not areas_str and not self.select_all_areas_var.get():
                messagebox.showerror("錯誤", "請輸入優先區域（價位）或勾選「選擇所有區域」")
                return
            
            if not ticket_count_str:
                messagebox.showerror("錯誤", "請輸入票數")
                return
            
            # 解析優先區域
            if self.select_all_areas_var.get() or not areas_str:
                preferred_areas = []
                self.log("✅ 將選擇所有區域（排除負面文字）")
            else:
                try:
                    preferred_areas = [int(x.strip()) for x in areas_str.split(',') if x.strip()]
                    if len(preferred_areas) == 0:
                        preferred_areas = []
                except ValueError:
                    messagebox.showerror("錯誤", "優先區域格式錯誤，請使用逗號分隔的數字，例如: 4800, 3800, 2800")
                    return
            
            # 解析票數
            try:
                ticket_count = int(ticket_count_str)
                if ticket_count <= 0:
                    raise ValueError("票數必須大於0")
            except ValueError:
                messagebox.showerror("錯誤", "票數必須是大於0的整數")
                return
            
            # 取得負面文字（可選）
            negative_text = self.negative_text_entry.get().strip()
            
            # 停用輸入框與開始按鈕（執行時鎖定可編輯項）
            self._lock_inputs_for_running(specific_game=specific_game)
            self.start_button.config(text="從頭開始", state=tk.NORMAL)
            self.pause_button.config(state=tk.NORMAL)
            
            # 儲存設定
            self.save_config()
            
            # 準備 target_date（可能是列表）
            if specific_game:
                # 特定場次：使用日期列表
                bot_target_date = target_dates if len(target_dates) > 0 else ""
            else:
                # 任意場次：不需要日期
                bot_target_date = ""
            
            self.bot = TicketBot(
                base_url=base_url,
                target_date=bot_target_date,
                preferred_areas=preferred_areas,
                ticket_count=ticket_count,
                ocr_captcha_with_submit=self.ocr_enabled_var.get(),
                ocr_captcha_force_submit=self.ocr_force_retry_var.get(),
                headless=False,
                browser="chrome",
                negative_text=negative_text,
                target_game_name=activity_name,
                specific_game=specific_game
            )
            
            # 設定 GUI 繼續事件
            self.bot.gui_continue_event = threading.Event()
            
            # 設定 GUI 回呼函式，用於更新介面
            self.bot.gui_callback = self.on_bot_callback
            
            # 重導 print 到日誌
            import sys
            self.original_stdout = sys.stdout
            sys.stdout = self
            
            # 在新執行緒中執行
            self.is_running = True
            self.bot_thread = threading.Thread(target=self.run_bot, daemon=True)
            self.bot_thread.start()
            
            self.status_label.config(text="執行中...", foreground="green")
            self.log("="*50)
            self.log("開始搶票流程...")
            self.log("執行模式: 完整流程")
            self.log(f"活動網址: {base_url}")
            self.log(f"活動名稱: {activity_name}")
            if specific_game:
                if len(target_dates) > 0:
                    self.log(f"目標日期: {', '.join(target_dates)}")
            else:
                self.log("場次選擇: 任意場次（選擇第一個可用）")
            self.log(f"優先區域: {preferred_areas if preferred_areas else '所有區域（排除負面文字）'}")
            self.log(f"票數: {ticket_count}")
            if negative_text:
                self.log(f"排除區域文字: {negative_text}")
            self.log("="*50)
            
        except Exception as e:
            messagebox.showerror("錯誤", f"啟動失敗: {str(e)}")
            self.reset_ui()
            
    def write(self, text):
        """重導 print 輸出到日誌"""
        if text.strip():
            self.log(text.rstrip())
            
    def flush(self):
        """實作 flush 方法"""
        pass
        
    def run_bot(self):
        """在新執行緒中執行搶票機器人（完整流程）"""
        try:
            # 執行搶票程序（會循環執行直到成功或手動停止）
            while self.is_running:
                # 檢查是否暫停（立即回應）
                if self.bot and not self.bot.pause_event.is_set():
                    self.bot.pause_event.wait()
                
                # 如果瀏覽器被關閉，需要重新初始化
                if not self.bot.driver:
                    self.log("⚠️ 瀏覽器已關閉，重新初始化...")
                    self.bot._init_driver()
                    # 重新開啟活動頁面
                    self.bot.driver.get(self.bot.base_url)
                    self._sleep_with_pause_check(2)
                
                success = self.bot.run()
                if success:
                    self.log("\n🎉 搶票流程完成！")
                    break
                else:
                    # 如果 run() 回傳 False，說明某個步驟失敗，等待一下後重試
                    if self.is_running:
                        self.log("⚠️ 搶票流程失敗，3 秒後重新開始...")
                        self._sleep_with_pause_check(3)
        except Exception as e:
            self.log(f"\n❌ 發生錯誤: {str(e)}")
            import traceback
            self.log(traceback.format_exc())
        finally:
            # 還原 stdout
            import sys
            sys.stdout = self.original_stdout
            if not self.is_running:
                # 只有在不是「從頭開始」的情況下才重設 UI
                self.root.after(0, self.reset_ui)
    
    def _sleep_with_pause_check(self, seconds: float):
        """
        可中斷的 sleep，如果暫停則等待恢復（GUI 版本）
        
        Args:
            seconds: 要等待的秒數
        """
        if not self.bot:
            import time
            time.sleep(seconds)
            return
        
        elapsed = 0.0
        check_interval = 0.1  # 每 0.1 秒檢查一次暫停狀態
        
        while elapsed < seconds:
            # 檢查是否暫停
            if not self.bot.pause_event.is_set():
                # 已暫停，等待恢復
                self.bot.pause_event.wait()
            
            # 计算剩余时间
            remaining = seconds - elapsed
            sleep_time = min(check_interval, remaining)
            import time
            time.sleep(sleep_time)
            elapsed += sleep_time
    
    def pause_bot(self):
        """暫停／繼續搶票（第二個按鈕的統一入口）"""
        if not self.bot:
            return
        
        # 如果程式未執行，不處理
        if not self.is_running:
            return
        
        # 1) 優先處理「等待使用者操作」場景
        # 此時按鈕文字已經被設定為「繼續」，語意是「繼續下一步」
        if self.is_waiting:
            # 在使用者按下「繼續」前，先把最新 GUI 設定套用到 bot
            self._apply_settings_to_bot()
            # 儲存當下輸入的設定
            self.save_config()
            # 通知 Bot：使用者已點擊「繼續」
            if hasattr(self.bot, 'gui_continue_event') and self.bot.gui_continue_event:
                self.bot.gui_continue_event.set()
                self.log("✅ 已點擊繼續")
            
            # 回復等待標記，由 Bot 在 _wait_for_continue 裡同步回復按鈕文字
            self.is_waiting = False
            # 使用者已經決定繼續執行，重新鎖定輸入框
            if self.is_running:
                self._lock_inputs_for_running()
            return
        
        # 2) 正常的暫停／繼續切換
        if not self.bot.pause_event.is_set():
            # 繼續：恢復暫停狀態
            # 在恢復前先同步最新設定
            self._apply_settings_to_bot()
            # 儲存當下輸入的設定
            self.save_config()
            self.bot.pause_event.set()
            self.pause_button.config(text="暫停")
            self.status_label.config(text="執行中...", foreground="green")
            self.log("\n▶️ 程式已繼續")
            # 繼續執行時，鎖定輸入框
            if self.is_running:
                self._lock_inputs_for_running()
        else:
            # 暫停：暫停程式
            self.bot.pause_event.clear()
            self.pause_button.config(text="繼續")
            self.status_label.config(text="已暫停", foreground="orange")
            self.log("\n⏸️ 程式已暫停（點擊「繼續」按鈕恢復）")
            
    def reset_settings(self):
        """
        重新設定參數：
        - 如果程式正在執行：只重新啟用／重設輸入框，不停止目前搶票流程
        - 如果程式未執行：完全重設 UI 狀態
        """
        if self.is_running:
            # 程式執行中：允許使用者修改參數，這些參數會在下一次「開始搶票／從頭開始」時生效
            self.url_entry.config(state=tk.NORMAL)
            self.activity_name_entry.config(state=tk.NORMAL)
            # 場次模式單選按鈕與日期輸入
            self.any_game_radio.config(state=tk.NORMAL)
            self.specific_game_radio.config(state=tk.NORMAL)
            for date_item in self.date_entries:
                date_item['entry'].config(state=tk.NORMAL)
            self.add_date_button.config(state=tk.NORMAL)
            self.remove_date_button.config(state=tk.NORMAL)
            # 區域、票數、排除文字等
            self.areas_entry.config(state=tk.NORMAL)
            self.select_all_checkbox.config(state=tk.NORMAL)
            self.ticket_count_entry.config(state=tk.NORMAL)
            self.negative_text_entry.config(state=tk.NORMAL)
            # OCR 設定
            self.ocr_enabled_check.config(state=tk.NORMAL)
            self.ocr_force_retry_check.config(state=tk.NORMAL)
            
            self.log("\n✅ 已重新啟用輸入框，你可以修改參數，新參數會在下次重新開始搶票時生效（目前流程不會被停止）")
        else:
            # 程式未執行：完全重設 UI
            self.reset_ui()
            self.log("✅ 所有輸入框已重新啟用，可以重新設定參數")
            
    def reset_ui(self):
        """重設介面狀態"""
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
        self.ocr_enabled_check.config(state=tk.NORMAL)
        self.ocr_force_retry_check.config(state=tk.NORMAL)
        self.start_button.config(text="開始搶票", state=tk.NORMAL)
        self.pause_button.config(state=tk.DISABLED, text="暫停")
        
        if not self.is_running:
            self.status_label.config(text="未執行", foreground="gray")
    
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
            game_selection = self.game_selection_var.get()
            specific_game = (game_selection == "specific")
            
            # 目標場次名稱與日期（僅完整流程，現在已不支援其他模式）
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
    
    def _lock_inputs_for_running(self, specific_game: bool = None):
        """
        在程序运行时锁定（禁用）所有会影响抢票流程的输入控件。
        可选参数 specific_game 用于在 start_bot 中复用，
        如果未传入则从当前 GUI 状态推断。
        """
        # 推断当前場次模式
        if specific_game is None:
            game_selection = self.game_selection_var.get()
            specific_game = (game_selection == "specific")

        # 基本输入
        self.url_entry.config(state=tk.DISABLED)
        self.activity_name_entry.config(state=tk.DISABLED)

        # 场次相关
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

        # OCR 设置在运行中也锁定，避免中途修改導致行為不一致
        self.ocr_enabled_check.config(state=tk.DISABLED)
        self.ocr_force_retry_check.config(state=tk.DISABLED)
            
    def save_config(self):
        """保存目前設定到檔案"""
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
                "ocr_enabled": self.ocr_enabled_var.get(),
                "ocr_force_retry": self.ocr_force_retry_var.get()
            }
            
            with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"保存設定失敗: {str(e)}")
    
    def load_config(self):
        """從檔案載入設定"""
        try:
            if not CONFIG_FILE.exists():
                return
            
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                config = json.load(f)
            
            # 載入設定到介面
            if "url" in config:
                self.url_entry.delete(0, tk.END)
                self.url_entry.insert(0, config.get("url", ""))
            
            if "activity_name" in config:
                self.activity_name_entry.delete(0, tk.END)
                self.activity_name_entry.insert(0, config.get("activity_name", ""))
            
            if "game_selection" in config:
                self.game_selection_var.set(config.get("game_selection", "any"))
                self.toggle_game_selection()  # 更新介面顯示
            
            if "dates" in config:
                dates = config.get("dates", [])
                # 清空現有日期輸入框
                while len(self.date_entries) > 1:
                    self.remove_date_entry()
                # 載入日期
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
            
            if "ocr_enabled" in config:
                self.ocr_enabled_var.set(config.get("ocr_enabled", False))
            if "ocr_force_retry" in config:
                self.ocr_force_retry_var.set(config.get("ocr_force_retry", True))
                
        except Exception as e:
            print(f"載入設定失敗: {str(e)}")
    
    def on_bot_callback(self, action, data):
        """Bot 回呼函式，用於更新 GUI 介面"""
        if action == 'set_waiting_state':
            # 設定等待狀態：當程式等待使用者操作時，按鈕顯示「繼續」
            self.root.after(0, lambda: self._set_waiting_state(data))
        # 其他 action（例如舊版的步驟4相關事件）直接忽略
    
    def _set_waiting_state(self, is_waiting):
        """設定等待狀態（在主執行緒中呼叫）"""
        try:
            # 紀錄目前是否處於等待使用者操作狀態
            self.is_waiting = bool(is_waiting)
            
            if is_waiting:
                # 程式等待使用者操作，按鈕顯示「繼續」
                self.pause_button.config(text="繼續")
                self.status_label.config(text="等待操作...", foreground="blue")
            else:
                # 回復正常狀態，按鈕顯示「暫停」
                # 僅在程式正在執行且未處於暫停狀態時回復為「暫停」
                if self.is_running and self.bot and self.bot.pause_event.is_set():
                    self.pause_button.config(text="暫停")
                    self.status_label.config(text="執行中...", foreground="green")
        except Exception as e:
            self.log(f"⚠️ 更新等待狀態失敗: {str(e)}")
    
    def on_closing(self):
        """關閉視窗時的處理"""
        # 保存設定
        self.save_config()
        
        if self.is_running:
            if messagebox.askyesno("確認", "搶票程式正在執行，確定要關閉嗎？瀏覽器將保持開啟狀態。"):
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
