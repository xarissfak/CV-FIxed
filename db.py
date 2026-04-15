"""
db.py — CSV persistence layer for CFU Counter Pro

New schema (v2):
  Date, Time, CFU, Dilution_Factor, Volume_mL, CFU_per_mL, Valid,
  Original, Marked, Notes

Backward compatible: v1 CSVs (6 cols) are auto-detected and converted
to the v2 format on load so the rest of the app always sees 10-column dicts.
"""

import csv
import logging
import math
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional

from config import config, CFU_MIN_VALID, CFU_MAX_VALID

logger = logging.getLogger(__name__)

# ── Schema constants ─────────────────────────────────────────────────────────
COLUMNS_V1 = ["Date", "Time", "CFU", "Original", "Marked", "Notes"]

COLUMNS_V2 = [
    "Date", "Time", "CFU",
    "Dilution_Factor", "Volume_mL", "CFU_per_mL", "Valid",
    "Original", "Marked", "Notes",
]

Row = Dict[str, str]   # always a 10-key dict after load


class CSVDatabase:
    COLUMNS = COLUMNS_V2   # the authoritative current schema

    def __init__(self):
        self.folder = Path(config.history_folder)
        self.folder.mkdir(exist_ok=True)
        self.csv_path = self.folder / "cfu_log.csv"
        self._ensure_header()

    # ── Schema detection & migration ─────────────────────────────────────────

    def _detect_version(self) -> int:
        """Return 1 or 2 by peeking at the CSV header."""
        if not self.csv_path.exists() or self.csv_path.stat().st_size == 0:
            return 2   # fresh file → write v2
        try:
            with open(self.csv_path, "r", encoding="utf-8") as f:
                header = next(csv.reader(f), [])
            return 1 if header == COLUMNS_V1 else 2
        except OSError:
            return 2

    def _ensure_header(self):
        """Write v2 header if the file is new or empty."""
        if not self.csv_path.exists() or self.csv_path.stat().st_size == 0:
            try:
                with open(self.csv_path, "w", newline="", encoding="utf-8") as f:
                    csv.writer(f).writerow(self.COLUMNS)
            except OSError as e:
                logger.error("Cannot create CSV: %s", e)

    # ── Static helpers ────────────────────────────────────────────────────────

    @staticmethod
    def calc_cfu_per_ml(cfu: int, dilution: float, volume: float) -> Optional[float]:
        """CFU/mL = N / (D × V).  Returns None if inputs are zero/negative."""
        if dilution <= 0 or volume <= 0 or cfu < 0:
            return None
        return cfu / (dilution * volume)

    @staticmethod
    def format_sci(value: Optional[float]) -> str:
        """Format as scientific notation string, e.g. '4.70e+05'."""
        if value is None or value <= 0:
            return "N/A"
        exp  = int(math.floor(math.log10(value)))
        mant = value / (10 ** exp)
        return f"{mant:.2f}e+{exp:02d}" if exp >= 0 else f"{mant:.2f}e{exp:03d}"

    @staticmethod
    def validity_tag(cfu: int) -> str:
        """Return 'OK', 'TFTC', or 'TNTC'."""
        if cfu < CFU_MIN_VALID:
            return "TFTC"
        if cfu > CFU_MAX_VALID:
            return "TNTC"
        return "OK"

    @staticmethod
    def _v1_to_v2(row: List[str]) -> Row:
        """Convert a v1 row (6 elements) to a v2 dict."""
        while len(row) < 6:
            row.append("")
        return {
            "Date":            row[0],
            "Time":            row[1],
            "CFU":             row[2],
            "Dilution_Factor": "N/A",
            "Volume_mL":       "N/A",
            "CFU_per_mL":      "N/A",
            "Valid":           "N/A",
            "Original":        row[3],
            "Marked":          row[4],
            "Notes":           row[5],
        }

    # ── Public API ────────────────────────────────────────────────────────────

    def append(
        self,
        cfu: int,
        dilution_factor: float,
        volume_ml: float,
        orig_name: str,
        marked_name: str,
        notes: str = "",
    ) -> bool:
        """Append one v2 measurement row. Returns True on success."""
        # If file currently holds v1 data, migrate it first
        if self._detect_version() == 1:
            self._migrate_v1_to_v2()

        now       = datetime.now()
        cfu_ml    = self.calc_cfu_per_ml(cfu, dilution_factor, volume_ml)
        row = [
            now.strftime("%d/%m/%Y"),
            now.strftime("%H:%M:%S"),
            str(cfu),
            str(dilution_factor),
            str(volume_ml),
            self.format_sci(cfu_ml),
            self.validity_tag(cfu),
            orig_name,
            marked_name,
            notes,
        ]
        try:
            with open(self.csv_path, "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(row)
            return True
        except OSError as e:
            logger.error("CSV write error: %s", e)
            return False

    def load_all(self) -> List[Row]:
        """
        Return all rows as a list of dicts (COLUMNS_V2 keys).
        Transparently upgrades v1 rows on the fly (does NOT rewrite the file).
        """
        rows: List[Row] = []
        if not self.csv_path.exists():
            return rows
        try:
            with open(self.csv_path, "r", encoding="utf-8") as f:
                reader = csv.reader(f)
                header = next(reader, None)
                if not header:
                    return rows
                is_v1 = (header == COLUMNS_V1)
                for raw in reader:
                    if not raw:
                        continue
                    if is_v1:
                        rows.append(self._v1_to_v2(raw))
                    else:
                        # Pad if row is shorter than expected (defensive)
                        while len(raw) < len(COLUMNS_V2):
                            raw.append("")
                        rows.append(dict(zip(COLUMNS_V2, raw)))
        except OSError as e:
            logger.error("CSV read error: %s", e)
        return rows

    def delete_row(self, index: int) -> bool:
        """Delete row by 0-based index (after header). Returns True on success."""
        rows = self.load_all()
        if index < 0 or index >= len(rows):
            return False
        rows.pop(index)
        try:
            with open(self.csv_path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(self.COLUMNS)
                for r in rows:
                    w.writerow([r.get(c, "") for c in self.COLUMNS])
            return True
        except OSError as e:
            logger.error("CSV delete error: %s", e)
            return False

    # ── Migration helper ──────────────────────────────────────────────────────

    def _migrate_v1_to_v2(self):
        """Rewrite the CSV file from v1 schema to v2 in place."""
        rows = self.load_all()   # returns dicts (already upgraded in memory)
        try:
            with open(self.csv_path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(self.COLUMNS)
                for r in rows:
                    w.writerow([r.get(c, "") for c in self.COLUMNS])
            logger.info("Migrated CSV from v1 to v2 schema.")
        except OSError as e:
            logger.error("Migration error: %s", e)

    @property
    def folder_path(self) -> Path:
        return self.folder
