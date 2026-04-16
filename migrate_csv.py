"""
migrate_csv.py — One-time migration: CSV → SQLite

Run this ONCE if you have an existing cfu_log.csv from the old version.
After running, your data is in cfu_data.db and the CSV is kept as backup.

Usage:
    python migrate_csv.py
    python migrate_csv.py --folder cfu_history   # custom folder
"""

import csv
import sys
import sqlite3
import argparse
import logging
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


COLUMNS_V1 = ["Date", "Time", "CFU", "Original", "Marked", "Notes"]
COLUMNS_V2 = [
    "Date", "Time", "CFU",
    "Dilution_Factor", "Volume_mL", "CFU_per_mL", "Valid",
    "Original", "Marked", "Notes",
]


def migrate(folder: str = "cfu_history") -> None:
    folder_path = Path(folder)
    csv_path    = folder_path / "cfu_log.csv"
    db_path     = folder_path / "cfu_data.db"

    if not csv_path.exists():
        logger.info("No CSV found at %s — nothing to migrate.", csv_path)
        return

    if db_path.exists():
        answer = input(f"⚠️  {db_path} already exists. Overwrite? [y/N] ").strip().lower()
        if answer != "y":
            logger.info("Aborted.")
            return
        db_path.unlink()

    # Read CSV
    rows = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader, [])
        is_v1  = (header == COLUMNS_V1)
        is_v2  = (header == COLUMNS_V2)

        if not is_v1 and not is_v2:
            logger.error("Unrecognised CSV header: %s", header)
            sys.exit(1)

        for raw in reader:
            if not raw:
                continue
            if is_v1:
                while len(raw) < 6:
                    raw.append("")
                row = {
                    "Date":            raw[0],
                    "Time":            raw[1],
                    "CFU":             raw[2],
                    "Dilution_Factor": "0.001",
                    "Volume_mL":       "0.1",
                    "CFU_per_mL":      "N/A",
                    "Valid":           "N/A",
                    "Original":        raw[3],
                    "Marked":          raw[4],
                    "Notes":           raw[5],
                }
            else:
                while len(raw) < 10:
                    raw.append("")
                row = dict(zip(COLUMNS_V2, raw))
            rows.append(row)

    logger.info("Read %d rows from %s", len(rows), csv_path)

    # Write SQLite
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE schema_version (version INTEGER NOT NULL);
        CREATE TABLE measurements (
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
        CREATE TABLE action_logs (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            action      TEXT NOT NULL,
            category    TEXT NOT NULL,
            user        TEXT,
            entity_type TEXT,
            entity_id   INTEGER,
            status      TEXT NOT NULL DEFAULT 'SUCCESS',
            old_data    TEXT,
            new_data    TEXT,
            error_msg   TEXT,
            details     TEXT
        );
    """)
    conn.execute("INSERT INTO schema_version (version) VALUES (1)")

    inserted = 0
    skipped  = 0
    for row in rows:
        try:
            cfu_val = int(row["CFU"]) if str(row["CFU"]).lstrip("-").isdigit() else 0
            try:
                dil = float(row["Dilution_Factor"])
            except (ValueError, TypeError):
                dil = 0.001
            try:
                vol = float(row["Volume_mL"])
            except (ValueError, TypeError):
                vol = 0.1

            conn.execute(
                """INSERT INTO measurements
                   (date, time, cfu, dilution_factor, volume_ml,
                    cfu_per_ml, valid, original, marked, notes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (row["Date"], row["Time"], cfu_val, dil, vol,
                 row["CFU_per_mL"], row["Valid"],
                 row["Original"], row["Marked"], row["Notes"]),
            )
            inserted += 1
        except Exception as exc:
            logger.warning("Skipping row %s: %s", row, exc)
            skipped += 1

    conn.commit()
    conn.close()

    logger.info("Migration complete: %d inserted, %d skipped.", inserted, skipped)
    logger.info("SQLite database: %s", db_path)
    logger.info("Original CSV kept as backup: %s", csv_path)

    # Log migration in audit trail
    conn2 = sqlite3.connect(str(db_path))
    conn2.execute(
        """INSERT INTO action_logs (action, category, status, details)
           VALUES ('MIGRATE', 'SYSTEM', 'SUCCESS', ?)""",
        (f"Imported {inserted} rows from {csv_path.name}",)
    )
    conn2.commit()
    conn2.close()
    logger.info("✅  Migration logged in audit trail.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrate CSV → SQLite for CFU Counter Pro")
    parser.add_argument("--folder", default="cfu_history", help="history folder path")
    args = parser.parse_args()
    migrate(args.folder)
