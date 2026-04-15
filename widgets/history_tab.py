"""
widgets/history_tab.py — Tab 3: History table + stats + export

Fixes vs original:
  • FIX: r[2] index access on raw list → uses dict keys (v2 schema)
  • FIX: delete_selected reverse-index calculation was brittle → now robust
  • NEW: shows Dilution_Factor, Volume_mL, CFU_per_mL, Valid columns
  • NEW: Valid column colour-coded (green=OK, yellow=TFTC, red=TNTC)
  • NEW: export_pdf passes last_image_path for embedded annotated image
  • NEW: stats shows Valid % alongside mean/min/max
"""

import os
import sys
import logging
from pathlib import Path

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem,
    QHeaderView, QMessageBox, QFileDialog,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont

from config import config
from db import CSVDatabase
from utils.export import export_csv, export_pdf

logger = logging.getLogger(__name__)

# Columns to show in the table (subset of COLUMNS_V2 — omit image filenames)
_SHOW_COLS = [
    "Date", "Time", "CFU",
    "Dilution_Factor", "Volume_mL", "CFU_per_mL", "Valid",
    "Notes",
]
_SHOW_HEADERS = [
    "Ημερομηνία", "Ώρα", "CFU",
    "Αραίωση (D)", "Όγκος (mL)", "CFU/mL", "Εγκυρότητα",
    "Σημειώσεις",
]

# Colour map for the Valid column
_VALID_COLOURS = {
    "OK":   QColor("#00cc66"),
    "TFTC": QColor("#ffaa00"),
    "TNTC": QColor("#ff3355"),
}


class HistoryTab(QWidget):
    def __init__(self, db: CSVDatabase, parent=None):
        super().__init__(parent)
        self.db = db
        self._build_ui()

    # ── UI ─────────────────────────────────────────────────────────────────
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        # ── Table ─────────────────────────────────────────────────────────
        self.table = QTableWidget()
        self.table.setColumnCount(len(_SHOW_COLS))
        self.table.setHorizontalHeaderLabels(_SHOW_HEADERS)
        self.table.horizontalHeader().setSectionResizeMode(
            len(_SHOW_COLS) - 1, QHeaderView.ResizeMode.Stretch   # Notes stretches
        )
        for i in range(len(_SHOW_COLS) - 1):
            self.table.horizontalHeader().setSectionResizeMode(
                i, QHeaderView.ResizeMode.ResizeToContents
            )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setStyleSheet("alternate-background-color: #222a2a;")
        self.table.setFont(QFont("Consolas", 9))
        self.table.horizontalHeader().setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))

        # ── Stats bar ─────────────────────────────────────────────────────
        self.stats_label = QLabel()
        self.stats_label.setStyleSheet("font-size:12px; color:#aaa;")
        self.stats_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # ── Button row ────────────────────────────────────────────────────
        btn_refresh = QPushButton("🔄  Ανανέωση")
        btn_refresh.clicked.connect(self.refresh)

        self.btn_del = QPushButton("🗑  Διαγραφή επιλεγμένης")
        self.btn_del.setStyleSheet(
            "QPushButton{background:#6a1a1a;}"
            "QPushButton:hover{background:#992222;}"
        )
        self.btn_del.clicked.connect(self._delete_selected)

        btn_csv = QPushButton("📊  Export CSV")
        btn_csv.clicked.connect(self._export_csv)

        btn_pdf = QPushButton("📄  Export PDF")
        btn_pdf.clicked.connect(self._export_pdf)

        btn_folder = QPushButton("📂  Άνοιγμα φακέλου")
        btn_folder.clicked.connect(self._open_folder)

        row_btns = QHBoxLayout()
        for b in [btn_refresh, self.btn_del, btn_csv, btn_pdf, btn_folder]:
            row_btns.addWidget(b)

        layout.addWidget(self.table, stretch=1)
        layout.addWidget(self.stats_label)
        layout.addLayout(row_btns)

        self.refresh()

    # ── Data ───────────────────────────────────────────────────────────────
    def refresh(self):
        """Reload all rows from the DB and repopulate the table."""
        rows = self.db.load_all()

        # Show newest first
        rows_display = list(reversed(rows))

        self.table.setRowCount(len(rows_display))
        for i, row in enumerate(rows_display):
            for j, col in enumerate(_SHOW_COLS):
                text = row.get(col, "")
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

                # ── NEW: colour-code the Valid column ──────────────────────
                if col == "Valid" and text in _VALID_COLOURS:
                    item.setForeground(_VALID_COLOURS[text])

                self.table.setItem(i, j, item)

        self._update_stats(rows)

    def _update_stats(self, rows):
        """Rebuild the stats line from a list of row-dicts."""
        if not rows:
            self.stats_label.setText("Δεν υπάρχουν μετρήσεις ακόμα.")
            return

        cfus: list[int] = []
        valid_count = 0
        for r in rows:
            cfu_str = r.get("CFU", "")
            if cfu_str.isdigit():
                cfus.append(int(cfu_str))
                if r.get("Valid") == "OK":
                    valid_count += 1

        if not cfus:
            self.stats_label.setText("Δεν υπάρχουν έγκυρες CFU τιμές.")
            return

        n = len(cfus)
        valid_pct = int(100 * valid_count / n) if n else 0
        self.stats_label.setText(
            f"Μετρήσεις: {n}  |  "
            f"Μέσος όρος: {sum(cfus)/n:.1f}  |  "
            f"Max: {max(cfus)}  |  Min: {min(cfus)}  |  "
            f"Έγκυρες (30–300): {valid_count} ({valid_pct}%)"
        )

    # ── Delete ─────────────────────────────────────────────────────────────
    def _delete_selected(self):
        sel = self.table.selectedItems()
        if not sel:
            QMessageBox.information(self, "Διαγραφή", "Επίλεξε πρώτα μια γραμμή.")
            return

        row_idx = self.table.row(sel[0])   # visual row (newest-first)

        # ── FIX: correct conversion from display-row to db-index ───────────
        # display is reversed, so display row 0 = last db row
        total   = len(self.db.load_all())
        db_idx  = total - 1 - row_idx

        reply = QMessageBox.question(
            self, "Διαγραφή",
            "Να διαγραφεί η επιλεγμένη εγγραφή;",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            if self.db.delete_row(db_idx):
                self.refresh()
            else:
                QMessageBox.critical(self, "Σφάλμα", "Αποτυχία διαγραφής!")

    # ── Export ─────────────────────────────────────────────────────────────
    def _export_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Αποθήκευση CSV", "cfu_export.csv", "CSV files (*.csv)"
        )
        if not path:
            return
        rows = self.db.load_all()
        if export_csv(rows, Path(path)):
            QMessageBox.information(self, "Export", f"CSV αποθηκεύτηκε:\n{path}")
        else:
            QMessageBox.critical(self, "Σφάλμα", "Αποτυχία export CSV!")

    def _export_pdf(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Αποθήκευση PDF", "cfu_report.pdf", "PDF files (*.pdf)"
        )
        if not path:
            return

        rows = self.db.load_all()

        # ── NEW: find most recent marked image to embed in PDF ─────────────
        last_img: Path | None = None
        for row in reversed(rows):
            img_name = row.get("Marked", "")
            if img_name:
                p = self.db.folder_path / img_name
                if p.exists():
                    last_img = p
                    break

        if export_pdf(
            rows, Path(path),
            lab_name=config.pdf_lab_name,
            operator=config.pdf_operator,
            last_image_path=last_img,
        ):
            QMessageBox.information(self, "Export", f"PDF αποθηκεύτηκε:\n{path}")
        else:
            QMessageBox.critical(
                self, "Σφάλμα",
                "Αποτυχία export PDF!\n"
                "Βεβαιώσου ότι έχεις εγκατεστημένο:\n  pip install reportlab",
            )

    def _open_folder(self):
        path = str(Path(config.history_folder).resolve())
        if sys.platform == "win32":
            os.startfile(path)
        elif sys.platform == "darwin":
            os.system(f'open "{path}"')
        else:
            os.system(f'xdg-open "{path}"')
