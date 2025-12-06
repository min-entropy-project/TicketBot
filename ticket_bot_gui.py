#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
搶票機器人圖形介面 - PySide6 (Qt) 重構版
完全解決 macOS 快捷鍵、複製貼上與介面卡頓問題
"""
import sys
import json
import threading
import time
from pathlib import Path

from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, 
                               QHBoxLayout, QFormLayout, QLabel, QLineEdit, 
                               QPushButton, QCheckBox, QRadioButton, QButtonGroup, 
                               QPlainTextEdit, QScrollArea, QFrame, QMessageBox, 
                               QGroupBox, QSizePolicy)
from PySide6.QtCore import Qt, Signal, Slot, QObject, QTimer
from PySide6.QtGui import QIcon

# 假設 ticket_bot.py 在同一個目錄下
from ticket_bot import TicketBot

CONFIG_FILE = Path(__file__).parent / "ticket_bot_config.json"

class EmittingStream(QObject):
    """
    用於將 stdout (print) 重導向到 Qt 的 Signal
    這樣可以安全地從背景執行緒更新 GUI
    """
    textWritten = Signal(str)

    def write(self, text):
        self.textWritten.emit(str(text))

    def flush(self):
        pass

class TicketBotWindow(QMainWindow):
    # 定義訊號，用於從背景執行緒更新 GUI
    update_status_signal = Signal(str, str) # text, color
    update_waiting_signal = Signal(bool)
    
    def __init__(self):
        super().__init__()
        self.setWindowTitle("TicketBot")

        if Path("icon.icns").exists():
            self.setWindowIcon(QIcon("icon.icns"))

        self.initial_width = 600
        self.initial_height = 400
        self.resize(self.initial_width, self.initial_height)
        
        # 機器人相關變數
        self.bot = None
        self.bot_thread = None
        self.is_running = False
        self.is_waiting = False
        
        # 重導 stdout 到介面
        self.sys_stdout = sys.stdout
        self.log_emitter = EmittingStream()
        self.log_emitter.textWritten.connect(self.append_log)
        sys.stdout = self.log_emitter
        
        self.setup_ui()
        self.load_config()
        
    def setup_ui(self):
        # 主容器
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        self.main_layout = QVBoxLayout(central_widget)
        self.main_layout.setSpacing(12)
        self.main_layout.setContentsMargins(15, 15, 15, 15)
        
        # 設置所有 QLineEdit 的統一樣式（圓角和內邊距）
        line_edit_style = """
            QLineEdit {
                border: 1px solid #ccc;
                border-radius: 6px;
                padding: 1px;
                background-color: white;
            }
            QLineEdit:focus {
                border: 1px solid #4A90E2;
                padding: 1px;
            }
            QLineEdit:disabled {
                background-color: #f5f5f5;
                color: #999;
                padding: 1px;
            }
        """
        self.setStyleSheet(self.styleSheet() + line_edit_style)
        
        # --- 基本設定區塊 ---
        basic_group = QGroupBox("基本設定")
        basic_group.setStyleSheet("QGroupBox { font-weight: bold; margin-top: 10px; }")
        basic_layout = QFormLayout()
        basic_layout.setSpacing(10)
        basic_layout.setContentsMargins(15, 25, 15, 15)
        # 設置標籤對齊方式為左對齊
        basic_layout.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        # 設置標籤的最小寬度，確保對齊
        basic_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("輸入搶票網址")
        self.url_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        basic_layout.addRow("搶票網址:", self.url_input)
        
        self.activity_input = QLineEdit()
        self.activity_input.setPlaceholderText("例如: TWICE")
        self.activity_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        basic_layout.addRow("活動名稱:", self.activity_input)
        
        self.ticket_count_input = QLineEdit("2")
        self.ticket_count_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        basic_layout.addRow("張數:", self.ticket_count_input)
        
        basic_group.setLayout(basic_layout)
        self.main_layout.addWidget(basic_group)
        
        # --- 進階設定切換按鈕 ---
        self.toggle_adv_btn = QPushButton("顯示進階設定 ▸")
        self.toggle_adv_btn.setCheckable(True)
        self.toggle_adv_btn.toggled.connect(self.toggle_advanced)
        self.toggle_adv_btn.setStyleSheet("""
            text-align: left;
            padding: 6px 10px;
            border: 1px solid #ccc;
            border-radius: 8px;
            background-color: #f0f0f0;
        """)
        self.main_layout.addWidget(self.toggle_adv_btn)
        
        # --- 進階設定容器 (預設隱藏) ---
        self.advanced_widget = QWidget()
        self.adv_layout = QVBoxLayout(self.advanced_widget)
        self.adv_layout.setSpacing(10)
        self.adv_layout.setContentsMargins(0, 0, 0, 0)
        
        # 1. 場次選擇
        game_group = QGroupBox("場次選擇")
        game_group.setStyleSheet("QGroupBox { font-weight: bold; margin-top: 10px; }")
        game_layout = QHBoxLayout()
        game_layout.setContentsMargins(15, 25, 15, 15)
        self.game_bg = QButtonGroup(self)
        self.radio_any = QRadioButton("任意場次")
        self.radio_specific = QRadioButton("特定場次")
        self.game_bg.addButton(self.radio_any, 0)
        self.game_bg.addButton(self.radio_specific, 1)
        self.radio_any.setChecked(True)
        self.radio_specific.toggled.connect(self.toggle_date_area)
        
        game_layout.addWidget(self.radio_any)
        game_layout.addWidget(self.radio_specific)
        game_layout.addStretch()
        game_group.setLayout(game_layout)
        self.adv_layout.addWidget(game_group)
        
        # 2. 日期輸入區 (可捲動，預設隱藏)
        self.date_area_widget = QWidget()
        self.date_layout_container = QVBoxLayout(self.date_area_widget)
        self.date_layout_container.setSpacing(8)
        self.date_layout_container.setContentsMargins(0, 0, 0, 0)
        
        # 日期列表捲動區
        date_label = QLabel("日期列表 (格式: 2026/03/20 (Fri.) 19:00):")
        date_label.setStyleSheet("font-weight: bold; margin-bottom: 5px;")
        self.date_layout_container.addWidget(date_label)
        
        self.date_scroll = QScrollArea()
        self.date_scroll.setWidgetResizable(True)
        self.date_scroll.setFixedHeight(120)
        self.date_scroll.setStyleSheet("QScrollArea { border: 1px solid #ccc; border-radius: 4px; }")
        self.date_list_widget = QWidget()
        self.date_list_layout = QVBoxLayout(self.date_list_widget)
        self.date_list_layout.setSpacing(5)
        self.date_list_layout.setContentsMargins(5, 5, 5, 5)
        self.date_list_layout.addStretch() # 讓輸入框往上頂
        self.date_scroll.setWidget(self.date_list_widget)
        
        self.date_entries = [] # 存放 QLineEdit
        
        # 日期操作按鈕
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)
        self.add_date_btn = QPushButton("+ 新增日期")
        self.add_date_btn.clicked.connect(self.add_date_row)
        self.del_date_btn = QPushButton("- 刪除日期")
        self.del_date_btn.clicked.connect(self.remove_date_row)
        btn_layout.addWidget(self.add_date_btn)
        btn_layout.addWidget(self.del_date_btn)
        btn_layout.addStretch()
        
        self.date_layout_container.addWidget(self.date_scroll)
        self.date_layout_container.addLayout(btn_layout)
        
        self.adv_layout.addWidget(self.date_area_widget)
        self.date_area_widget.setVisible(False) # 初始隱藏
        
        # 3. 區域與關鍵字
        area_group = QGroupBox("區域與排除")
        area_group.setStyleSheet("QGroupBox { font-weight: bold; margin-top: 10px; }")
        area_layout = QFormLayout()
        area_layout.setSpacing(10)
        area_layout.setContentsMargins(15, 25, 15, 15)
        # 設置標籤對齊方式為左對齊
        area_layout.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        # 設置欄位擴展策略
        area_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        
        self.chk_all_areas = QCheckBox("選擇所有區域 (排除負面文字)")
        self.chk_all_areas.setChecked(True)
        self.chk_all_areas.toggled.connect(self.toggle_area_input)
        
        self.area_input = QLineEdit()
        self.area_input.setPlaceholderText("4800, 3800, 2800")
        self.area_input.setEnabled(False)
        self.area_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        
        area_layout.addRow(self.chk_all_areas)
        area_layout.addRow("優先區域:", self.area_input)
        
        self.negative_input = QLineEdit()
        self.negative_input.setPlaceholderText("視線遮蔽, 輪椅席")
        self.negative_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        area_layout.addRow("排除關鍵字:", self.negative_input)
        
        area_group.setLayout(area_layout)
        self.adv_layout.addWidget(area_group)
        
        # 4. OCR 設定
        ocr_group = QGroupBox("驗證碼設定")
        ocr_group.setStyleSheet("QGroupBox { font-weight: bold; margin-top: 10px; }")
        ocr_layout = QHBoxLayout()
        ocr_layout.setSpacing(15)
        ocr_layout.setContentsMargins(15, 25, 15, 15)
        self.chk_ocr_enable = QCheckBox("啟用 OCR")
        self.chk_ocr_retry = QCheckBox("錯誤自動重試")
        self.chk_ocr_retry.setChecked(True)
        ocr_layout.addWidget(self.chk_ocr_enable)
        ocr_layout.addWidget(self.chk_ocr_retry)
        ocr_layout.addStretch()
        ocr_group.setLayout(ocr_layout)
        self.adv_layout.addWidget(ocr_group)
        
        self.main_layout.addWidget(self.advanced_widget)
        self.advanced_widget.setVisible(False) # 初始隱藏
        
        # --- 分隔線 ---
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        separator.setStyleSheet("color: #ddd;")
        self.main_layout.addWidget(separator)
        
        # --- 控制按鈕區 ---
        ctrl_layout = QHBoxLayout()
        ctrl_layout.setSpacing(10)
        self.btn_start = QPushButton("開始搶票")
        self.btn_start.clicked.connect(self.start_bot)
        self.btn_start.setStyleSheet("""
            font-weight: bold;
            font-size: 14px;
            padding: 6px 10px;
            border: 1px solid #ccc;
            border-radius: 8px;
            background-color: #4A90E2;
            color: white;
        """)
        
        self.btn_pause = QPushButton("暫停")
        self.btn_pause.clicked.connect(self.pause_bot)
        self.btn_pause.setEnabled(False)
        self.btn_pause.setStyleSheet("""
            padding: 6px 10px;
            border: 1px solid #ccc;
            border-radius: 8px;
            background-color: #f0f0f0;
        """)
        
        
        ctrl_layout.addWidget(self.btn_start)
        ctrl_layout.addWidget(self.btn_pause)
        ctrl_layout.addStretch()
        self.main_layout.addLayout(ctrl_layout)
        
        # --- 狀態顯示 ---
        self.lbl_status = QLabel("狀態: 未執行")
        self.lbl_status.setStyleSheet("color: gray; font-weight: bold; padding: 5px;")
        self.main_layout.addWidget(self.lbl_status)
        
        # --- 日誌區域 ---
        log_group = QGroupBox("執行日誌")
        log_group.setStyleSheet("QGroupBox { font-weight: bold; margin-top: 10px; }")
        log_layout = QVBoxLayout()
        log_layout.setContentsMargins(10, 25, 10, 10)
        
        self.log_text = QPlainTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setStyleSheet("""
            QPlainTextEdit {
                font-family: 'Monaco', 'Menlo', 'Consolas', monospace;
                font-size: 11px;
                background-color: #f5f5f5;
                border: 1px solid #ddd;
                border-radius: 4px;
                padding: 8px;
            }
        """)
        # 設置大小策略，確保日誌區域可以正確擴展
        self.log_text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        log_layout.addWidget(self.log_text)
        
        log_group.setLayout(log_layout)
        self.main_layout.addWidget(log_group)
        
        # 設置主布局的 stretch factor，確保日誌區域可以擴展
        self.main_layout.setStretchFactor(basic_group, 0)
        self.main_layout.setStretchFactor(self.advanced_widget, 0)
        self.main_layout.setStretchFactor(log_group, 1)
        
        # 連接自定義訊號
        self.update_status_signal.connect(self.update_status_gui)
        self.update_waiting_signal.connect(self.update_waiting_gui)

    # --- UI 邏輯 ---
    
    def toggle_advanced(self, checked):
        self.advanced_widget.setVisible(checked)
        self.toggle_adv_btn.setText("隱藏進階設定 ▲" if checked else "顯示進階設定 ▸")
        # 當隱藏進階設定時，恢復窗口大小
        if not checked:
            # 使用 QTimer 延遲調整，確保布局更新完成
            def restore_size():
                self.adjustSize()
                self.resize(self.initial_width, self.initial_height)
            QTimer.singleShot(100, restore_size)
        
    def toggle_date_area(self, checked):
        self.date_area_widget.setVisible(checked)
        # 如果切換到特定場次且沒有日期，自動加一行
        if checked and not self.date_entries:
            self.add_date_row()

    def add_date_row(self, text=""):
        row_widget = QLineEdit()
        if text:
            row_widget.setText(text)
        else:
            row_widget.setPlaceholderText("2026/03/20 (Fri.) 19:00")
            
        self.date_entries.append(row_widget)
        # 插入到 layout 中 (倒數第二個位置，保留 stretch)
        count = self.date_list_layout.count()
        self.date_list_layout.insertWidget(count - 1, row_widget)
    
    def remove_date_row(self):
        if self.date_entries:
            widget = self.date_entries.pop()
            widget.deleteLater() # 從記憶體移除
            
    def toggle_area_input(self, checked):
        self.area_input.setEnabled(not checked)
        if checked:
            self.area_input.clear()

    @Slot(str)
    def append_log(self, text):
        """追加日誌並自動滾動到底部"""
        self.log_text.appendPlainText(text.rstrip('\n'))
        # 確保滾動到底部
        scrollbar = self.log_text.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    @Slot(str, str)
    def update_status_gui(self, text, color):
        self.lbl_status.setText(f"狀態: {text}")
        self.lbl_status.setStyleSheet(f"color: {color}")

    @Slot(bool)
    def update_waiting_gui(self, is_waiting):
        self.is_waiting = is_waiting
        if is_waiting:
            self.btn_pause.setText("繼續")
            self.update_status_gui("等待操作...", "blue")
        else:
            if self.is_running and self.bot and self.bot.pause_event.is_set():
                self.btn_pause.setText("暫停")
                self.update_status_gui("執行中...", "green")

    # --- 機器人邏輯 ---

    def start_bot(self):
        if self.is_running:
            # 從頭開始邏輯
            if self.bot:
                self._apply_settings_to_bot()
                self.save_config()
            
            if self.bot and self.bot.driver:
                try:
                    url = self.url_input.text().strip()
                    print(f"\n{'='*30}\n🔄 從頭開始...\n網址: {url}")
                    self.bot.base_url = url
                    self.bot.driver.get(url)
                    time.sleep(2)
                    self.bot.restart_from_step1 = True
                    self.bot_thread = threading.Thread(target=self.run_bot_thread, daemon=True)
                    self.bot_thread.start()
                    return
                except Exception as e:
                    print(f"重導失敗: {e}")
            
            self.is_running = False
            self.reset_ui_state()
            self.is_running = True
            self.btn_start.setText("從頭開始")
            
        else:
            self.is_running = True
            
        # 參數驗證與讀取
        try:
            url = self.url_input.text().strip()
            activity = self.activity_input.text().strip()
            count_str = self.ticket_count_input.text().strip()
            
            if not url or not activity or not count_str:
                QMessageBox.warning(self, "錯誤", "請檢查必填欄位")
                return

            try:
                ticket_count = int(count_str)
            except ValueError:
                QMessageBox.warning(self, "錯誤", "票數必須為整數")
                return

            is_specific = self.radio_specific.isChecked()
            dates = []
            if is_specific:
                dates = [w.text().strip() for w in self.date_entries if w.text().strip()]
                if not dates:
                    QMessageBox.warning(self, "錯誤", "特定場次請至少輸入一個日期")
                    return

            areas = []
            if not self.chk_all_areas.isChecked():
                raw_area = self.area_input.text().strip()
                if raw_area:
                    try:
                        areas = [int(x.strip()) for x in raw_area.split(',') if x.strip()]
                    except ValueError:
                        QMessageBox.warning(self, "錯誤", "區域價格格式錯誤 (應為: 4800, 3800)")
                        return

            self._lock_inputs(True)
            self.btn_start.setText("從頭開始")
            self.btn_pause.setEnabled(True)
            self.save_config()

            # 初始化 Bot
            target_date = dates if is_specific else ""
            
            self.bot = TicketBot(
                base_url=url,
                target_date=target_date,
                preferred_areas=areas,
                ticket_count=ticket_count,
                ocr_captcha_with_submit=self.chk_ocr_enable.isChecked(),
                ocr_captcha_force_submit=self.chk_ocr_retry.isChecked(),
                headless=False,
                browser="chrome",
                negative_text=self.negative_input.text().strip(),
                target_game_name=activity,
                specific_game=is_specific
            )
            
            self.bot.gui_continue_event = threading.Event()
            self.bot.gui_callback = self.on_bot_callback_bridge
            
            self.bot_thread = threading.Thread(target=self.run_bot_thread, daemon=True)
            self.bot_thread.start()
            self.update_status_gui("執行中...", "green")
            print("="*30)
            print("開始搶票流程 (PySide6)...")

        except Exception as e:
            QMessageBox.critical(self, "錯誤", f"啟動失敗: {e}")
            self.reset_ui_state()

    def run_bot_thread(self):
        try:
            while self.is_running:
                if self.bot and not self.bot.pause_event.is_set():
                    self.bot.pause_event.wait()
                
                if not self.bot.driver:
                    print("瀏覽器初始化中...")
                    self.bot._init_driver()
                    self.bot.driver.get(self.bot.base_url)
                    time.sleep(2)
                
                success = self.bot.run()
                if success:
                    print("\n🎉 搶票流程完成！")
                    break
                else:
                    if self.is_running:
                        print("⚠️ 流程失敗，3 秒後重試...")
                        self._thread_sleep_check(3)
        except Exception as e:
            print(f"\n❌ 錯誤: {e}")
        finally:
            if not self.is_running:
                # 使用 invokeMethod 或 Signal 回主執行緒重置 UI
                # 這裡簡單處理，因為 reset_settings 是在主執行緒按鈕觸發
                pass

    def pause_bot(self):
        if not self.bot or not self.is_running: return

        # 情況 A: 等待使用者操作 (驗證碼/選位)
        if self.is_waiting:
            self._apply_settings_to_bot()
            self.save_config()
            if hasattr(self.bot, 'gui_continue_event'):
                self.bot.gui_continue_event.set()
                print("✅ 已點擊繼續")
            self.is_waiting = False
            self.update_waiting_gui(False)
            self._lock_inputs(True)
            return

        # 情況 B: 一般暫停
        if not self.bot.pause_event.is_set():
            # 繼續
            self._apply_settings_to_bot()
            self.save_config()
            self.bot.pause_event.set()
            self.btn_pause.setText("暫停")
            self.update_status_gui("執行中...", "green")
            print("\n▶️ 程式已繼續")
            self._lock_inputs(True)
        else:
            # 暫停
            self.bot.pause_event.clear()
            self.btn_pause.setText("繼續")
            self.update_status_gui("已暫停", "orange")
            print("\n⏸️ 程式已暫停")
            self._lock_inputs(False) # 暫停時允許修改

    def reset_settings(self):
        if self.is_running:
            self._lock_inputs(False)
            print("\n✅ 輸入框已解鎖，可修改參數")
        else:
            self.reset_ui_state()
            print("✅ 所有設定已重置")

    def _thread_sleep_check(self, seconds):
        if not self.bot:
            time.sleep(seconds)
            return
        elapsed = 0.0
        while elapsed < seconds:
            if not self.bot.pause_event.is_set():
                self.bot.pause_event.wait()
            time.sleep(0.1)
            elapsed += 0.1

    def on_bot_callback_bridge(self, action, data):
        # 橋接非 Qt 執行緒到 Qt Signal
        if action == 'set_waiting_state':
            self.update_waiting_signal.emit(data)

    def _apply_settings_to_bot(self):
        # 同步 GUI 設定到 Bot (簡化版)
        if not self.bot: return
        try:
            url = self.url_input.text().strip()
            if url: self.bot.base_url = url
            # ... (其餘參數同步邏輯同上)
            self.bot.ticket_count = int(self.ticket_count_input.text())
        except: pass

    def _lock_inputs(self, locked):
        self.url_input.setEnabled(not locked)
        self.activity_input.setEnabled(not locked)
        self.ticket_count_input.setEnabled(not locked)
        self.radio_any.setEnabled(not locked)
        self.radio_specific.setEnabled(not locked)
        # ... 鎖定其他元件
        
    def reset_ui_state(self):
        self._lock_inputs(False)
        self.btn_start.setText("開始搶票")
        self.btn_pause.setText("暫停")
        self.btn_pause.setEnabled(False)
        self.update_status_gui("未執行", "gray")

    def save_config(self):
        data = {
            "url": self.url_input.text(),
            "activity_name": self.activity_input.text(),
            "ticket_count": self.ticket_count_input.text(),
            "game_selection": "specific" if self.radio_specific.isChecked() else "any",
            "dates": [w.text() for w in self.date_entries],
            "select_all_areas": self.chk_all_areas.isChecked(),
            "areas": self.area_input.text(),
            "negative_text": self.negative_input.text(),
            "ocr_enabled": self.chk_ocr_enable.isChecked(),
            "ocr_force_retry": self.chk_ocr_retry.isChecked()
        }
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def load_config(self):
        if not CONFIG_FILE.exists(): return
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                
            self.url_input.setText(data.get("url", ""))
            self.activity_input.setText(data.get("activity_name", ""))
            self.ticket_count_input.setText(data.get("ticket_count", "2"))
            
            if data.get("game_selection") == "specific":
                self.radio_specific.setChecked(True)
            else:
                self.radio_any.setChecked(True)
                
            # 載入日期
            dates = data.get("dates", [])
            for d in dates:
                self.add_date_row(d)
                
            self.chk_all_areas.setChecked(data.get("select_all_areas", True))
            self.area_input.setText(data.get("areas", ""))
            self.negative_input.setText(data.get("negative_text", ""))
            self.chk_ocr_enable.setChecked(data.get("ocr_enabled", False))
            self.chk_ocr_retry.setChecked(data.get("ocr_force_retry", True))
            
        except Exception as e:
            print(f"設定載入失敗: {e}")

    def closeEvent(self, event):
        self.save_config()
        if self.is_running:
            reply = QMessageBox.question(self, "確認", "程式正在執行，確定要關閉嗎？", 
                                         QMessageBox.Yes | QMessageBox.No)
            if reply == QMessageBox.No:
                event.ignore()
                return
            self.is_running = False
        event.accept()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = TicketBotWindow()
    window.show()
    sys.exit(app.exec())