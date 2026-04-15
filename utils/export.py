"""
utils/export.py — Export utilities: PDF report + filtered CSV
Requires: reportlab  (pip install reportlab)

Changes vs original:
  • export_csv() — updated header + accepts List[dict] (v2 schema)
  • export_pdf() — shows Dilution, Volume, CFU/mL, Valid columns; embeds last image
"""

import csv
import logging
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional

logger = logging.getLogger(__name__)

Row = Dict[str, str]

# Columns shown in the exported CSV and PDF table
EXPORT_COLUMNS = [
    "Date", "Time", "CFU",
    "Dilution_Factor", "Volume_mL", "CFU_per_mL", "Valid",
    "Notes",
]
EXPORT_HEADERS = [
    "Date", "Time", "CFU",
    "Dilution (D)", "Volume (mL)", "CFU/mL", "Valid",
    "Notes",
]


# ── CSV ───────────────────────────────────────────────────────────────────────

def export_csv(rows: List[Row], dest_path: Path) -> bool:
    """Write rows (list of dicts) to a CSV at dest_path. Returns True on success."""
    try:
        with open(dest_path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(EXPORT_HEADERS)
            for row in rows:
                w.writerow([row.get(c, "") for c in EXPORT_COLUMNS])
        return True
    except OSError as e:
        logger.error("CSV export error: %s", e)
        return False


# ── PDF ───────────────────────────────────────────────────────────────────────

def export_pdf(
    rows: List[Row],
    dest_path: Path,
    lab_name: str = "CFU Counter Pro",
    operator: str = "",
    last_image_path: Optional[Path] = None,
) -> bool:
    """
    Generate a PDF lab report.
    Returns True on success; False if reportlab is missing or write fails.
    """
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib import colors
        from reportlab.lib.units import cm
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.enums import TA_CENTER
        from reportlab.platypus import (
            SimpleDocTemplate, Table, TableStyle,
            Paragraph, Spacer, HRFlowable, Image as RLImage,
        )
    except ImportError:
        logger.error("reportlab not installed — cannot export PDF")
        return False

    try:
        W, H = A4
        doc = SimpleDocTemplate(
            str(dest_path), pagesize=A4,
            leftMargin=2*cm, rightMargin=2*cm,
            topMargin=2*cm,  bottomMargin=2*cm,
        )
        styles = getSampleStyleSheet()

        title_style = ParagraphStyle(
            "CFUTitle", parent=styles["Title"],
            fontSize=18, textColor=colors.HexColor("#003366"),
            spaceAfter=4,
        )
        meta_style = ParagraphStyle(
            "CFUMeta", parent=styles["Normal"],
            fontSize=9, textColor=colors.HexColor("#555555"),
        )
        section_style = ParagraphStyle(
            "CFUSection", parent=styles["Normal"],
            fontName="Helvetica-Bold", fontSize=11,
            textColor=colors.HexColor("#003366"),
            spaceBefore=14, spaceAfter=6,
        )

        story = []

        # ── Header ───────────────────────────────────────────────────────
        story.append(Paragraph("CFU Counter Pro — Laboratory Report", title_style))
        meta_parts = [f"Laboratory: <b>{lab_name}</b>"]
        if operator:
            meta_parts.append(f"Operator: <b>{operator}</b>")
        meta_parts.append(
            f"Generated: <b>{datetime.now().strftime('%d/%m/%Y  %H:%M')}</b>"
        )
        story.append(Paragraph("  |  ".join(meta_parts), meta_style))
        story.append(HRFlowable(
            width="100%", thickness=1,
            color=colors.HexColor("#003366"), spaceAfter=12,
        ))

        # ── Summary statistics ────────────────────────────────────────────
        cfu_vals: list[int] = []
        valid_count = 0
        for r in rows:
            try:
                v = int(r.get("CFU", ""))
                cfu_vals.append(v)
                if r.get("Valid") == "OK":
                    valid_count += 1
            except (ValueError, TypeError):
                pass

        if cfu_vals:
            n = len(cfu_vals)
            story.append(Paragraph("Summary Statistics", section_style))
            stat_data = [
                ["Measurements", "Mean CFU", "Min CFU", "Max CFU",
                 "Valid (30–300)", "Valid %"],
                [
                    str(n),
                    f"{sum(cfu_vals)/n:.1f}",
                    str(min(cfu_vals)),
                    str(max(cfu_vals)),
                    str(valid_count),
                    f"{100*valid_count//n}%",
                ],
            ]
            col_w = [(W - 4*cm) / 6] * 6
            stat_tbl = Table(stat_data, colWidths=col_w)
            stat_tbl.setStyle(TableStyle([
                ("BACKGROUND",   (0, 0), (-1, 0), colors.HexColor("#003366")),
                ("TEXTCOLOR",    (0, 0), (-1, 0), colors.white),
                ("FONTNAME",     (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE",     (0, 0), (-1, -1), 9),
                ("ALIGN",        (0, 0), (-1, -1), "CENTER"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1),
                 [colors.HexColor("#EAF2FF"), colors.white]),
                ("GRID",         (0, 0), (-1, -1), 0.4,
                 colors.HexColor("#AAAAAA")),
                ("TOPPADDING",   (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING",(0, 0), (-1, -1), 5),
            ]))
            story.append(stat_tbl)
            story.append(Spacer(1, 10))

        # ── Last annotated image ──────────────────────────────────────────
        if last_image_path and last_image_path.exists():
            story.append(Paragraph("Last Annotated Image", section_style))
            try:
                img = RLImage(str(last_image_path), width=10*cm, height=7.5*cm)
                story.append(img)
                story.append(Spacer(1, 10))
            except Exception as e:
                logger.warning("Could not embed image: %s", e)

        # ── Data table ────────────────────────────────────────────────────
        story.append(Paragraph("Measurement Log", section_style))

        # Column widths: Notes gets remaining space
        fixed_widths = [2.2, 1.8, 1.4, 2.0, 1.8, 2.4, 1.5]   # cm
        avail = W - 4*cm
        notes_w = avail - sum(w * cm for w in fixed_widths)
        col_widths = [w * cm for w in fixed_widths] + [notes_w]

        tbl_data = [EXPORT_HEADERS]
        for row in rows:
            tbl_data.append([row.get(c, "") for c in EXPORT_COLUMNS])

        tbl = Table(tbl_data, colWidths=col_widths, repeatRows=1)

        # Colour-code the Valid column (index 6)
        valid_idx = EXPORT_COLUMNS.index("Valid")
        valid_styles = []
        for i, row in enumerate(rows, start=1):
            tag = row.get("Valid", "")
            if tag == "OK":
                colour = colors.HexColor("#006600")
            elif tag == "TFTC":
                colour = colors.HexColor("#CC7700")
            elif tag == "TNTC":
                colour = colors.HexColor("#CC0033")
            else:
                colour = colors.HexColor("#888888")
            valid_styles.append(
                ("TEXTCOLOR", (valid_idx, i), (valid_idx, i), colour)
            )

        tbl.setStyle(TableStyle([
            ("BACKGROUND",     (0, 0), (-1, 0), colors.HexColor("#003366")),
            ("TEXTCOLOR",      (0, 0), (-1, 0), colors.white),
            ("FONTNAME",       (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE",       (0, 0), (-1, -1), 8),
            ("ALIGN",          (0, 0), (-1, 0), "CENTER"),
            ("ALIGN",          (0, 1), (-1, -1), "CENTER"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1),
             [colors.HexColor("#F5F9FF"), colors.white]),
            ("GRID",           (0, 0), (-1, -1), 0.3,
             colors.HexColor("#BBBBBB")),
            ("TOPPADDING",     (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING",  (0, 0), (-1, -1), 4),
            ("FONTNAME",       (0, 1), (-1, -1), "Helvetica"),
        ] + valid_styles))
        story.append(tbl)

        # ── Footer note ───────────────────────────────────────────────────
        story.append(Spacer(1, 16))
        story.append(Paragraph(
            "<font size='7' color='#888888'>"
            "Valid range: 30–300 CFU/plate.  "
            "TFTC = Too Few To Count.  "
            "TNTC = Too Numerous To Count.  "
            "CFU/mL = N / (D × V)."
            "</font>",
            styles["Normal"],
        ))

        doc.build(story)
        return True

    except Exception as e:
        logger.error("PDF export error: %s", e)
        return False
