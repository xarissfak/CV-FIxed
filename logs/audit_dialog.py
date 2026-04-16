"""
logs/audit_dialog.py — Audit Trail Viewer Dialog
Ported and adapted from LB_LMS / dialogs/logs_dialog.py

Shows the action_logs table from CFUDatabase with:
  • Filterable table (category + status)
  • Row detail panel (old/new data as JSON)
  • Colour-coded status (SUCCESS=green, ERROR=red)
  • "Clear old logs" button (default: 90 days)

Python 3.8 + PyQt5 compatible.
"""

import json
import logging
from typing import Optional

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QComboBox,
    QMessageBox, QTextEdit, QSplitter, QWidget,
)
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont, QColor

logger = logging.getLogger(__name__)

# Colours for status column
_STATUS_COLORS = {
    "SUCCESS": QColor("#00cc66"),
    "ERROR":   QColor("#ff3355"),
    "PENDING": QColor("#ffaa00"),
}

_COLUMNS = ["Ώρα", "Ενέργεια", "Κατηγορία", "Κατάσταση", "Οντότητα", "Λεπτομέρειες"]


class AuditLogDialog(QDialog):
    """Full-screen dialog showing the audit trail from CFUDatabase."""

    def __init__(self, db, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("📋  Audit Trail — Ιστορικό Ενεργειών")
        self.setMinimumSize(960, 580)
        self._build()
        self._load()

    # ── UI ────────────────────────────────────────────────────────────────

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        # Title
        title = QLabel("📋  Audit Trail — Ιστορικό Ενεργειών")
        f = QFont()
        f.setPointSize(14)
        f.setBold(True)
        title.setFont(f)
        root.addWidget(title)

        # Filter bar
        bar = QHBoxLayout()

        self.combo_cat = QComboBox()
        for label, val in [
            ("Όλες οι κατηγορίες", ""),
            ("MEASUREMENT",        "MEASUREMENT"),
            ("SETTINGS",           "SETTINGS"),
            ("EXPORT",             "EXPORT"),
            ("SYSTEM",             "SYSTEM"),
        ]:
            self.combo_cat.addItem(label, val)
        self.combo_cat.currentIndexChanged.connect(self._load)

        self.combo_status = QComboBox()
        for label, val in [
            ("Όλα",     ""),
            ("SUCCESS", "SUCCESS"),
            ("ERROR",   "ERROR"),
            ("PENDING", "PENDING"),
        ]:
            self.combo_status.addItem(label, val)
        self.combo_status.currentIndexChanged.connect(self._load)

        btn_refresh = QPushButton("🔄  Ανανέωση")
        btn_refresh.clicked.connect(self._load)
        btn_clear   = QPushButton("🗑  Εκκαθάριση (>90 ημέρες)")
        btn_clear.clicked.connect(self._clear_old)

        bar.addWidget(QLabel("Κατηγορία:"))
        bar.addWidget(self.combo_cat)
        bar.addWidget(QLabel("Κατάσταση:"))
        bar.addWidget(self.combo_status)
        bar.addStretch()
        bar.addWidget(btn_refresh)
        bar.addWidget(btn_clear)
        root.addLayout(bar)

        # Splitter: table (top) + detail (bottom)
        splitter = QSplitter(Qt.Vertical)

        self.table = QTableWidget()
        self.table.setColumnCount(len(_COLUMNS))
        self.table.setHorizontalHeaderLabels(_COLUMNS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self._show_detail)
        splitter.addWidget(self.table)

        detail_widget = QWidget()
        detail_layout = QVBoxLayout(detail_widget)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_label = QLabel("🔍  Λεπτομέρειες εγγραφής:")
        detail_label.setStyleSheet("font-weight:bold; font-size:12px;")
        self.detail_text = QTextEdit()
        self.detail_text.setReadOnly(True)
        self.detail_text.setMaximumHeight(160)
        self.detail_text.setStyleSheet(
            "background:#1a1a1a; color:#ccc; font-family:monospace; font-size:12px;"
        )
        detail_layout.addWidget(detail_label)
        detail_layout.addWidget(self.detail_text)
        splitter.addWidget(detail_widget)

        splitter.setSizes([380, 160])
        root.addWidget(splitter)

        # Close button
        btn_close = QPushButton("Κλείσιμο")
        btn_close.clicked.connect(self.accept)
        root.addWidget(btn_close, alignment=Qt.AlignRight)

    # ── Data loading ──────────────────────────────────────────────────────

    def _load(self) -> None:
        cat    = self.combo_cat.currentData()    or None
        status = self.combo_status.currentData() or None
        logs   = self.db.get_logs(limit=500, category=cat, status=status)

        self.table.setRowCount(len(logs))
        self._logs_cache = logs

        for i, entry in enumerate(logs):
            ts      = entry.get("timestamp", "")
            action  = entry.get("action",   "")
            cat_val = entry.get("category", "")
            st      = entry.get("status",   "")
            eid     = str(entry.get("entity_id") or "")
            details = entry.get("details") or entry.get("error_msg") or ""

            for j, text in enumerate([ts, action, cat_val, st, eid, details]):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignCenter)
                if j == 3 and st in _STATUS_COLORS:
                    item.setForeground(_STATUS_COLORS[st])
                self.table.setItem(i, j, item)

        self.detail_text.clear()

    def _show_detail(self) -> None:
        sel = self.table.selectedItems()
        if not sel:
            return
        row_idx = self.table.row(sel[0])
        if row_idx >= len(self._logs_cache):
            return
        entry = self._logs_cache[row_idx]

        lines = []
        lines.append(f"ID:         {entry.get('id', '')}")
        lines.append(f"Timestamp:  {entry.get('timestamp', '')}")
        lines.append(f"Action:     {entry.get('action', '')}  [{entry.get('category', '')}]")
        lines.append(f"Status:     {entry.get('status', '')}")
        lines.append(f"User:       {entry.get('user') or '—'}")
        lines.append(f"Entity:     {entry.get('entity_type') or '—'}  id={entry.get('entity_id') or '—'}")
        if entry.get("old_data"):
            lines.append("\nOld data:")
            lines.append(json.dumps(entry["old_data"], indent=2, ensure_ascii=False))
        if entry.get("new_data"):
            lines.append("\nNew data:")
            lines.append(json.dumps(entry["new_data"], indent=2, ensure_ascii=False))
        if entry.get("error_msg"):
            lines.append(f"\nError: {entry['error_msg']}")
        if entry.get("details"):
            lines.append(f"\nDetails: {entry['details']}")

        self.detail_text.setPlainText("\n".join(lines))

    # ── Actions ───────────────────────────────────────────────────────────

    def _clear_old(self) -> None:
        reply = QMessageBox.question(
            self, "Εκκαθάριση logs",
            "Να διαγραφούν logs παλιότερα από 90 ημέρες;",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        try:
            import sqlite3
            conn = self.db._get_conn(self.db.db_path) if hasattr(self.db, 'db_path') else None
            if conn:
                conn.execute(
                    "DELETE FROM action_logs "
                    "WHERE datetime(timestamp) < datetime('now', '-90 days')"
                )
                conn.commit()
                conn.close()
                QMessageBox.information(self, "Εκκαθάριση", "Παλιά logs διαγράφηκαν ✅")
                self._load()
        except Exception as exc:
            QMessageBox.critical(self, "Σφάλμα", str(exc))
