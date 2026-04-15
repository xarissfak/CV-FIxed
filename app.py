"""
app.py — CFUApp: Main window — assembles all tabs, owns shared resources
No logic changes; tabs remain identical to original.
"""

import sys
import logging
from PyQt5.QtWidgets import QMainWindow, QTabWidget, QMessageBox
from PyQt5.QtGui import QFont
from PyQt5.QtCore import Qt

from config import config
from db import CSVDatabase
from threads import DetectionThread
from model_wrapper import ModelWrapper
from widgets.live_tab import LiveTab
from widgets.capture_tab import CaptureTab
from widgets.history_tab import HistoryTab
from widgets.settings_tab import SettingsTab

logger = logging.getLogger(__name__)

STYLE = """
QMainWindow, QWidget, QTabWidget {
    background-color: #1a1a1a;
    color: #ffffff;
}
QTabBar::tab {
    background: #2d2d2d;
    color: #aaa;
    padding: 10px 22px;
    font-size: 13px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}
QTabBar::tab:selected { background: #0078d4; color: white; }
QTabBar::tab:hover    { background: #3a3a3a; }

QPushButton {
    background-color: #0078d4;
    border: none;
    padding: 10px 16px;
    font-size: 13px;
    border-radius: 6px;
    color: white;
}
QPushButton:hover    { background-color: #106ebe; }
QPushButton:disabled { background-color: #3a3a3a; color: #666; }

QLabel  { color: #ffffff; }
QGroupBox {
    border: 1px solid #444;
    border-radius: 6px;
    margin-top: 8px;
    padding: 8px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 4px;
}

QTableWidget {
    background-color: #1e1e1e;
    gridline-color: #333;
    color: white;
}
QHeaderView::section {
    background-color: #2d2d2d;
    color: white;
    padding: 6px;
    border: none;
}

QDoubleSpinBox, QSpinBox, QLineEdit, QPlainTextEdit, QComboBox {
    background-color: #2a2a2a;
    color: #fff;
    border: 1px solid #555;
    border-radius: 4px;
    padding: 4px;
}
QComboBox::drop-down { border: none; }
QComboBox QAbstractItemView {
    background: #2a2a2a;
    color: #fff;
    selection-background-color: #0078d4;
}

QScrollBar:vertical {
    background: #2a2a2a;
    width: 10px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #555;
    border-radius: 5px;
    min-height: 20px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }

QScrollBar:horizontal {
    background: #2a2a2a;
    height: 10px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal {
    background: #555;
    border-radius: 5px;
    min-width: 20px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
"""


class CFUApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("CFU Counter Pro — Lab Edition")
        self.resize(1366, 768)
        self.setMinimumSize(1100, 650)
        self.setStyleSheet(STYLE)

        # ── Shared resources ──────────────────────────────────────────────
        try:
            self.model = ModelWrapper(config.model_path)
        except Exception as e:
            QMessageBox.critical(
                self, "Model Error",
                f"Αποτυχία φόρτωσης model:\n{config.model_path}\n\n{e}",
            )
            sys.exit(1)

        self.db         = CSVDatabase()
        self.det_thread = DetectionThread(self.model, parent=self)

        # ── Tabs ──────────────────────────────────────────────────────────
        self.live_tab     = LiveTab(self.det_thread)
        self.capture_tab  = CaptureTab(
            self.model, self.db, lambda: self.live_tab.current_frame
        )
        self.history_tab  = HistoryTab(self.db)
        self.settings_tab = SettingsTab()

        tabs = QTabWidget()
        tabs.setFont(QFont("Segoe UI", 11))
        tabs.addTab(self.live_tab,     "  📷  LIVE Detection  ")
        tabs.addTab(self.capture_tab,  "  🔬  Capture & Edit  ")
        tabs.addTab(self.history_tab,  "  📋  History  ")
        tabs.addTab(self.settings_tab, "  ⚙️   Settings  ")

        tabs.currentChanged.connect(self._on_tab_change)
        self.setCentralWidget(tabs)

    def _on_tab_change(self, idx: int):
        if idx == 2:   # History tab — always refresh on switch
            self.history_tab.refresh()

    # ── Lifecycle ─────────────────────────────────────────────────────────
    def closeEvent(self, event):
        self.live_tab.cleanup()
        self.det_thread.stop()
        event.accept()
