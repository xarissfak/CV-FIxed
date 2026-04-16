"""
db.py — CFU Counter Pro · SQLite persistence layer (Sprint 1)

Replaces the old CSV-based CSVDatabase with a proper SQLite backend.

Public API is 100% backward-compatible:
  • CFUDatabase.append()      — same signature
  • CFUDatabase.load_all()    — returns same List[Dict] with same keys
  • CFUDatabase.delete_row()  — same 0-based index behaviour
  • CFUDatabase.folder_path   — same Path property
  • All static helpers        — calc_cfu_per_ml / format_sci / validity_tag

New additions (Sprint 1):
  • log_action()   — writes to action_logs table (Audit Trail)
  • get_logs()     — read audit trail entries
  • schema_version table — foundation for future migrations

Python 3.8 compatible (no X | Y union syntax, no list[T]).
"""

import json
import math
import sqlite3
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from config import config, CFU_MIN_VALID, CFU_MAX_VALID

logger = logging.getLogger(__name__)

CURRENT_SCHEMA_VERSION = 1

# Row keys returned by load_all() — identical to old COLUMNS_V2
ROW_KEYS = [
    "Date", "Time", "CFU",
    "Dilution_Factor", "Volume_mL", "CFU_per_mL", "Valid",
    "Original", "Marked", "Notes",
]

Row = Dict[str, str]

# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _get_conn(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


_DDL = """
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS measurements (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    date            TEXT    NOT NULL,
    time            TEXT    NOT NULL,
    cfu             INTEGER NOT NULL,
    dilution_factor REAL    NOT NULL,
    volume_ml       REAL    NOT NULL,
    cfu_per_ml      TEXT    DEFAULT 'N/A',
    valid           TEXT    NOT NULL DEFAULT 'OK',
    original        TEXT    DEFAULT '',
    marked          TEXT    DEFAULT '',
    notes           TEXT    DEFAULT '',
    created_at      TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS action_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp   TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    action      TEXT    NOT NULL,
    category    TEXT    NOT NULL,
    user        TEXT,
    entity_type TEXT,
    entity_id   INTEGER,
    status      TEXT    NOT NULL DEFAULT 'SUCCESS',
    old_data    TEXT,
    new_data    TEXT,
    error_msg   TEXT,
    details     TEXT
);
"""


def _init_db(db_path: Path) -> None:
    conn = _get_conn(db_path)
    try:
        conn.executescript(_DDL)
        if conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 0:
            conn.execute(
                "INSERT INTO schema_version (version) VALUES (?)",
                (CURRENT_SCHEMA_VERSION,)
            )
        conn.commit()
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# CFUDatabase
# ─────────────────────────────────────────────────────────────────────────────

class CFUDatabase:
    """SQLite-backed store. Drop-in replacement for the old CSVDatabase."""

    def __init__(self) -> None:
        self.folder = Path(config.history_folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.db_path = self.folder / "cfu_data.db"
        _init_db(self.db_path)
        logger.info("CFUDatabase opened: %s", self.db_path)

    # ── Static helpers ────────────────────────────────────────────────────

    @staticmethod
    def calc_cfu_per_ml(cfu: int, dilution: float, volume: float) -> Optional[float]:
        if dilution <= 0 or volume <= 0 or cfu < 0:
            return None
        return cfu / (dilution * volume)

    @staticmethod
    def format_sci(value: Optional[float]) -> str:
        if value is None or value <= 0:
            return "N/A"
        exp  = int(math.floor(math.log10(value)))
        mant = value / (10 ** exp)
        return f"{mant:.2f}e+{exp:02d}" if exp >= 0 else f"{mant:.2f}e{exp:03d}"

    @staticmethod
    def validity_tag(cfu: int) -> str:
        if cfu < CFU_MIN_VALID:
            return "TFTC"
        if cfu > CFU_MAX_VALID:
            return "TNTC"
        return "OK"

    # ── Write ─────────────────────────────────────────────────────────────

    def append(
        self,
        cfu: int,
        dilution_factor: float,
        volume_ml: float,
        orig_name: str,
        marked_name: str,
        notes: str = "",
    ) -> bool:
        now       = datetime.now()
        cfu_ml    = self.calc_cfu_per_ml(cfu, dilution_factor, volume_ml)
        cfu_sci   = self.format_sci(cfu_ml)
        valid_tag = self.validity_tag(cfu)
        try:
            conn = _get_conn(self.db_path)
            conn.execute(
                """INSERT INTO measurements
                   (date, time, cfu, dilution_factor, volume_ml,
                    cfu_per_ml, valid, original, marked, notes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (now.strftime("%d/%m/%Y"), now.strftime("%H:%M:%S"),
                 cfu, dilution_factor, volume_ml,
                 cfu_sci, valid_tag, orig_name, marked_name, notes),
            )
            conn.commit()
            row_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            conn.close()
            self.log_action(
                "CREATE", "MEASUREMENT",
                entity_type="measurement", entity_id=row_id,
                new_data={"cfu": cfu, "cfu_per_ml": cfu_sci,
                          "valid": valid_tag, "dilution": dilution_factor,
                          "volume_ml": volume_ml},
            )
            return True
        except Exception as exc:
            logger.error("append() failed: %s", exc)
            self.log_action("CREATE", "MEASUREMENT", status="ERROR", error_msg=str(exc))
            return False

    # ── Read ──────────────────────────────────────────────────────────────

    def load_all(self) -> List[Row]:
        try:
            conn = _get_conn(self.db_path)
            rows = conn.execute(
                "SELECT * FROM measurements ORDER BY id ASC"
            ).fetchall()
            conn.close()
            return [self._row_to_dict(r) for r in rows]
        except Exception as exc:
            logger.error("load_all() failed: %s", exc)
            return []

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Row:
        return {
            "Date":            row["date"],
            "Time":            row["time"],
            "CFU":             str(row["cfu"]),
            "Dilution_Factor": str(row["dilution_factor"]),
            "Volume_mL":       str(row["volume_ml"]),
            "CFU_per_mL":      row["cfu_per_ml"] or "N/A",
            "Valid":           row["valid"],
            "Original":        row["original"] or "",
            "Marked":          row["marked"] or "",
            "Notes":           row["notes"] or "",
        }

    # ── Delete ────────────────────────────────────────────────────────────

    def delete_row(self, index: int) -> bool:
        try:
            conn = _get_conn(self.db_path)
            ids = conn.execute(
                "SELECT id FROM measurements ORDER BY id ASC"
            ).fetchall()
            if index < 0 or index >= len(ids):
                conn.close()
                return False
            target_id = ids[index]["id"]
            old = conn.execute(
                "SELECT * FROM measurements WHERE id = ?", (target_id,)
            ).fetchone()
            old_data = dict(old) if old else {}
            conn.execute("DELETE FROM measurements WHERE id = ?", (target_id,))
            conn.commit()
            conn.close()
            self.log_action(
                "DELETE", "MEASUREMENT",
                entity_type="measurement", entity_id=target_id,
                old_data=old_data,
            )
            return True
        except Exception as exc:
            logger.error("delete_row(%d) failed: %s", index, exc)
            return False

    # ── Audit Trail ───────────────────────────────────────────────────────

    def log_action(
        self,
        action: str,
        category: str,
        status: str = "SUCCESS",
        entity_type: Optional[str] = None,
        entity_id: Optional[int] = None,
        user: Optional[str] = None,
        old_data: Optional[Dict] = None,
        new_data: Optional[Dict] = None,
        error_msg: Optional[str] = None,
        details: Optional[str] = None,
    ) -> int:
        try:
            conn = _get_conn(self.db_path)
            conn.execute(
                """INSERT INTO action_logs
                   (action, category, status, entity_type, entity_id, user,
                    old_data, new_data, error_msg, details)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (action, category, status, entity_type, entity_id, user,
                 json.dumps(old_data) if old_data else None,
                 json.dumps(new_data) if new_data else None,
                 error_msg, details),
            )
            conn.commit()
            log_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            conn.close()
            return log_id
        except Exception as exc:
            logger.warning("log_action failed (non-fatal): %s", exc)
            return -1

    def get_logs(
        self,
        limit: int = 200,
        category: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Dict]:
        try:
            sql    = "SELECT * FROM action_logs WHERE 1=1"
            params: List = []
            if category:
                sql += " AND category = ?"
                params.append(category)
            if status:
                sql += " AND status = ?"
                params.append(status)
            sql += " ORDER BY id DESC LIMIT ?"
            params.append(limit)
            conn = _get_conn(self.db_path)
            rows = conn.execute(sql, params).fetchall()
            conn.close()
            result = []
            for r in rows:
                d = dict(r)
                for field in ("old_data", "new_data"):
                    if d.get(field):
                        try:
                            d[field] = json.loads(d[field])
                        except Exception:
                            pass
                result.append(d)
            return result
        except Exception as exc:
            logger.error("get_logs() failed: %s", exc)
            return []

    # ── Properties ────────────────────────────────────────────────────────

    @property
    def folder_path(self) -> Path:
        return self.folder


# Backward-compatibility alias — existing imports keep working unchanged
CSVDatabase = CFUDatabase
