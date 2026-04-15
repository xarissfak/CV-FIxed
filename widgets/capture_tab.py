"""
widgets/capture_tab.py — Tab 2: Capture, edit (add/remove/draw), undo/redo,
                         Dilution Factor Calculator, save

Fixes vs original:
  • BUG: manhattanLength() → euclidean_hit_test() for correct circular hit-test
  • BUG: r.boxes / r.boxes.xyxy without None check → crash on 0 detections
  • BUG: colony_radius logic duplicated in _refresh & save → centralised
  • BUG: db.append() called with old 4-arg signature → updated to v2 (6 args)
  • NEW: DilutionPanel embedded below count label — real-time CFU/mL + validity
  • NEW: dilution_factor & volume_ml persisted to config on every save
"""

import copy
import math
import cv2
import logging
from dataclasses import dataclass
from enum import Enum, auto
from datetime import datetime
from pathlib import Path
import shutil

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QMessageBox, QPlainTextEdit, QButtonGroup,
    QGroupBox, QComboBox, QDoubleSpinBox, QFrame, QSizePolicy,
)
from PyQt6.QtCore import Qt, QPoint, pyqtSignal
from PyQt6.QtGui import QPixmap, QImage, QPainter, QPen, QColor, QFont

from config import config, DILUTION_LABELS, DILUTION_VALUES, CFU_MIN_VALID, CFU_MAX_VALID
from db import CSVDatabase
from utils.image_utils import window_to_image_coords, ResizableImageLabel, euclidean_hit_test, colony_radius

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
#  Data model
# ═══════════════════════════════════════════════════════════════════════════════

class EditMode(Enum):
    POINT = auto()
    DRAW  = auto()


@dataclass
class Colony:
    cx: int    # center x in original image px
    cy: int    # center y
    bw: int    # bounding-box width  (px)
    bh: int    # bounding-box height (px)

    def to_yolo(self, img_w: int, img_h: int) -> str:
        return (
            f"0 {self.cx/img_w:.6f} {self.cy/img_h:.6f} "
            f"{self.bw/img_w:.6f} {self.bh/img_h:.6f}"
        )

    def as_qpoint(self) -> QPoint:
        return QPoint(self.cx, self.cy)

    @property
    def radius(self) -> int:
        return max(self.bw, self.bh) // 2


# ═══════════════════════════════════════════════════════════════════════════════
#  ClickableLabel  (unchanged except docstring)
# ═══════════════════════════════════════════════════════════════════════════════

class ClickableLabel(ResizableImageLabel):
    """
    ResizableImageLabel with mouse event handling:
      • POINT mode: click  → point_clicked(img_x, img_y)
      • DRAW  mode: drag   → circle_drawn(img_cx, img_cy, radius)
                             + live rubber-band overlay while dragging
    """
    point_clicked = pyqtSignal(int, int)       # image coords
    circle_drawn  = pyqtSignal(int, int, int)  # image cx, cy, radius

    _DRAG_THRESH = 6   # px before a drag is recognised

    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.setMouseTracking(True)
        self._orig_w   = 1
        self._orig_h   = 1
        self.mode: EditMode = EditMode.POINT
        self._press_pos  = None
        self._cur_pos    = None
        self._dragging   = False

    def set_original_size(self, w: int, h: int):
        self._orig_w = w
        self._orig_h = h

    def _to_img(self, lp: QPoint):
        return window_to_image_coords(
            lp.x(), lp.y(), 0, 0,
            self.width(), self.height(),
            self._orig_w, self._orig_h,
        )

    # ── mouse ──────────────────────────────────────────────────────────────
    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._press_pos = event.pos()
        self._cur_pos   = event.pos()
        self._dragging  = False

    def mouseMoveEvent(self, event):
        if self._press_pos is None:
            return
        d = event.pos() - self._press_pos
        if not self._dragging and (
            abs(d.x()) > self._DRAG_THRESH or abs(d.y()) > self._DRAG_THRESH
        ):
            self._dragging = True
        if self._dragging:
            self._cur_pos = event.pos()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self._press_pos is None:
            return
        press, cur = self._press_pos, event.pos()
        self._press_pos = None
        self._cur_pos   = None
        was_drag        = self._dragging
        self._dragging  = False
        self.update()

        if was_drag and self.mode == EditMode.DRAW:
            img_s = self._to_img(press)
            img_e = self._to_img(cur)
            if img_s and img_e:
                r = max(4, int(math.hypot(img_e[0] - img_s[0], img_e[1] - img_s[1])))
                self.circle_drawn.emit(img_s[0], img_s[1], r)
        else:
            coords = self._to_img(press)
            if coords:
                self.point_clicked.emit(*coords)

    # ── rubber-band overlay ────────────────────────────────────────────────
    def paintEvent(self, event):
        super().paintEvent(event)
        if (
            self.mode == EditMode.DRAW
            and self._dragging
            and self._press_pos is not None
            and self._cur_pos  is not None
        ):
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            sx, sy = self._press_pos.x(), self._press_pos.y()
            ex, ey = self._cur_pos.x(),   self._cur_pos.y()
            r = int(math.hypot(ex - sx, ey - sy))
            # outer glow
            p.setPen(QPen(QColor(255, 200, 0, 60), 8))
            p.drawEllipse(QPoint(sx, sy), r, r)
            # dashed ring
            p.setPen(QPen(QColor(255, 200, 0), 2, Qt.PenStyle.DashLine))
            p.drawEllipse(QPoint(sx, sy), r, r)
            # crosshair
            p.setPen(QPen(QColor(255, 200, 0), 1))
            p.drawLine(sx - 10, sy, sx + 10, sy)
            p.drawLine(sx, sy - 10, sx, sy + 10)
            # radius text
            p.setPen(QPen(QColor(255, 230, 100)))
            p.drawText(sx + r + 4, sy - 4, f"r={r}px")
            p.end()


# ═══════════════════════════════════════════════════════════════════════════════
#  DilutionPanel  (NEW)
# ═══════════════════════════════════════════════════════════════════════════════

class DilutionPanel(QGroupBox):
    """
    Embedded Dilution Factor Calculator.
    Call update_count(n) whenever the colony count changes.
    Call get_dilution_factor() / get_volume_ml() to retrieve current values.
    """

    def __init__(self, parent=None):
        super().__init__("🧮  Dilution Factor  —  CFU/mL Calculator", parent)
        self.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        self._cfu = 0
        self._build()

    # ── construction ───────────────────────────────────────────────────────
    def _build(self):
        root = QVBoxLayout(self)
        root.setSpacing(6)

        # ── row 1: inputs ─────────────────────────────────────────────────
        row1 = QHBoxLayout()

        lbl_d = QLabel("Dilution (D):")
        lbl_d.setFont(QFont("Segoe UI", 9))
        lbl_d.setStyleSheet("color:#aaa; border:none;")

        self.combo_dil = QComboBox()
        self.combo_dil.addItems(DILUTION_LABELS)
        self.combo_dil.setCurrentIndex(config.dilution_index)
        self.combo_dil.setFont(QFont("Consolas", 9))
        self.combo_dil.setMinimumWidth(180)
        self.combo_dil.currentIndexChanged.connect(self._recalc)

        lbl_v = QLabel("Volume (mL):")
        lbl_v.setFont(QFont("Segoe UI", 9))
        lbl_v.setStyleSheet("color:#aaa; border:none;")

        self.spin_vol = QDoubleSpinBox()
        self.spin_vol.setRange(0.001, 1.0)
        self.spin_vol.setSingleStep(0.05)
        self.spin_vol.setDecimals(3)
        self.spin_vol.setValue(config.volume_ml)
        self.spin_vol.setFont(QFont("Consolas", 9))
        self.spin_vol.setMaximumWidth(90)
        self.spin_vol.valueChanged.connect(self._recalc)

        row1.addWidget(lbl_d)
        row1.addWidget(self.combo_dil)
        row1.addSpacing(12)
        row1.addWidget(lbl_v)
        row1.addWidget(self.spin_vol)
        row1.addStretch()

        # ── row 2: formula + result ────────────────────────────────────────
        row2 = QHBoxLayout()

        self.lbl_formula = QLabel()
        self.lbl_formula.setFont(QFont("Consolas", 8))
        self.lbl_formula.setStyleSheet("color:#666; border:none;")

        self.lbl_result = QLabel("CFU/mL: —")
        self.lbl_result.setFont(QFont("Consolas", 12, QFont.Weight.Bold))
        self.lbl_result.setStyleSheet("color:#00e5ff; border:none;")

        row2.addWidget(self.lbl_formula)
        row2.addStretch()
        row2.addWidget(self.lbl_result)

        # ── row 3: validity badge ──────────────────────────────────────────
        self.lbl_valid = QLabel("")
        self.lbl_valid.setFont(QFont("Segoe UI", 9))
        self.lbl_valid.setWordWrap(True)
        self.lbl_valid.setMinimumHeight(26)
        self.lbl_valid.setStyleSheet(
            "border-radius:5px; padding:3px 10px;"
        )

        root.addLayout(row1)
        root.addLayout(row2)
        root.addWidget(self.lbl_valid)

        self.update_count(0)

    # ── public API ─────────────────────────────────────────────────────────
    def update_count(self, cfu: int):
        self._cfu = cfu
        self._recalc()

    def get_dilution_factor(self) -> float:
        return DILUTION_VALUES[self.combo_dil.currentIndex()]

    def get_volume_ml(self) -> float:
        return self.spin_vol.value()

    def get_cfu_per_ml(self) -> float | None:
        d = self.get_dilution_factor()
        v = self.get_volume_ml()
        if d <= 0 or v <= 0:
            return None
        return self._cfu / (d * v)

    # ── private ────────────────────────────────────────────────────────────
    def _recalc(self):
        d = self.get_dilution_factor()
        v = self.get_volume_ml()
        n = self._cfu

        self.lbl_formula.setText(f"CFU/mL  =  {n} / ({d} × {v})")

        cfu_ml = self.get_cfu_per_ml()
        if cfu_ml is not None and cfu_ml > 0:
            exp  = int(math.floor(math.log10(cfu_ml)))
            mant = cfu_ml / (10 ** exp)
            self.lbl_result.setText(
                f"CFU/mL:  {cfu_ml:,.0f}   ({mant:.2f} × 10^{exp})"
            )
        else:
            self.lbl_result.setText("CFU/mL: —")

        # validity
        if n <= 0:
            self._set_valid_style(
                "  ○  Κάνε Capture & Detect για υπολογισμό", "neutral"
            )
        elif n < CFU_MIN_VALID:
            self._set_valid_style(
                f"  ⚠  TFTC — Πολύ λίγες αποικίες ({n} < {CFU_MIN_VALID}). "
                "Χρησιμοποίησε λιγότερο αραιωμένο δείγμα.", "warn"
            )
        elif n > CFU_MAX_VALID:
            self._set_valid_style(
                f"  ✗  TNTC — Πολλές αποικίες ({n} > {CFU_MAX_VALID}). "
                "Αύξησε την αραίωση.", "bad"
            )
        else:
            self._set_valid_style(
                f"  ✓  Έγκυρο αποτέλεσμα — {n} αποικίες "
                f"εντός αποδεκτού εύρους ({CFU_MIN_VALID}–{CFU_MAX_VALID}).", "ok"
            )

    def _set_valid_style(self, msg: str, kind: str):
        styles = {
            "ok":      "color:#00ff88; background:#002214; border:1px solid #005522;",
            "warn":    "color:#fbbf24; background:#2a2000; border:1px solid #664400;",
            "bad":     "color:#ff4466; background:#2a0010; border:1px solid #660022;",
            "neutral": "color:#666;    background:#1a1a1a; border:1px solid #333;",
        }
        self.lbl_valid.setText(msg)
        self.lbl_valid.setStyleSheet(
            styles.get(kind, styles["neutral"])
            + " border-radius:5px; padding:3px 10px;"
        )


# ═══════════════════════════════════════════════════════════════════════════════
#  CaptureTab
# ═══════════════════════════════════════════════════════════════════════════════

class CaptureTab(QWidget):
    def __init__(self, model, db: CSVDatabase, get_current_frame_fn, parent=None):
        super().__init__(parent)
        self.model     = model
        self.db        = db
        self.get_frame = get_current_frame_fn

        self.original_image: cv2.typing.MatLike | None = None
        self.colonies: list[Colony] = []
        self._undo_stack: list[list[Colony]] = []
        self._redo_stack: list[list[Colony]] = []
        self._default_box_size = 44

        self._build_ui()

    # ── UI construction ────────────────────────────────────────────────────
    def _build_ui(self):
        # ── Top: image canvas (left) + controls (right) ───────────────────
        h_split = QHBoxLayout()
        h_split.setSpacing(10)

        # ── LEFT: canvas + count ──────────────────────────────────────────
        left = QVBoxLayout()

        self.edit_label = ClickableLabel()
        self.edit_label.setStyleSheet("background:#000; font-size:16px; color:#fff;")
        self.edit_label.point_clicked.connect(self._on_point_clicked)
        self.edit_label.circle_drawn.connect(self._on_circle_drawn)

        self.count_label = QLabel("Αποικίες: —")
        self.count_label.setStyleSheet(
            "font-size:26px; color:#ff9900; font-weight:bold;"
        )
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        left.addWidget(self.edit_label, stretch=1)
        left.addWidget(self.count_label)

        # ── RIGHT: controls (fixed width) ────────────────────────────────
        right = QVBoxLayout()
        right.setSpacing(8)

        # Mode selector
        toggle_style = """
            QPushButton {
                background:#2d2d2d; color:#aaa;
                border:1px solid #555; padding:9px 18px;
                border-radius:5px; font-size:13px;
            }
            QPushButton:checked {
                background:#0078d4; color:white; border:1px solid #0078d4;
            }
            QPushButton:hover:!checked { background:#3a3a3a; }
        """
        self.btn_point = QPushButton("🖱  Point  (κλικ)")
        self.btn_point.setCheckable(True)
        self.btn_point.setChecked(True)
        self.btn_point.setStyleSheet(toggle_style)
        self.btn_point.setToolTip(
            "Κλικ σε κενό → προσθήκη  |  Κλικ σε κύκλο → διαγραφή"
        )

        self.btn_draw = QPushButton("⭕  Draw  (drag)")
        self.btn_draw.setCheckable(True)
        self.btn_draw.setStyleSheet(toggle_style)
        self.btn_draw.setToolTip(
            "Κλικ+drag → σχεδίασε κύκλο ελεύθερου μεγέθους\n"
            "Ιδανικό για μεγάλες / απλωμένες αποικίες"
        )

        self._mode_grp = QButtonGroup(self)
        self._mode_grp.addButton(self.btn_point, 0)
        self._mode_grp.addButton(self.btn_draw,  1)
        self._mode_grp.idClicked.connect(self._set_mode)

        row_mode = QHBoxLayout()
        row_mode.addWidget(QLabel("Λειτουργία:"))
        row_mode.addWidget(self.btn_point)
        row_mode.addWidget(self.btn_draw)
        row_mode.addStretch()

        hint = QLabel(
            "Point: κλικ=ΠΡΟΣΘΗΚΗ · κλικ σε κύκλο=ΔΙΑΓΡΑΦΗ"
            "   ‖   Draw: κλικ+drag=ΜΕΓΑΛΗ ΑΠΟΙΚΙΑ"
        )
        hint.setStyleSheet("color:#555; font-size:10px;")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setWordWrap(True)

        # Action buttons
        btn_capture = QPushButton("📸  CAPTURE & DETECT")
        btn_capture.clicked.connect(self.capture)
        btn_capture.setMinimumHeight(38)

        self.btn_undo  = QPushButton("↩  Undo")
        self.btn_redo  = QPushButton("↪  Redo")
        self.btn_clear = QPushButton("🗑  Καθαρισμός")
        self.btn_undo.clicked.connect(self.undo)
        self.btn_redo.clicked.connect(self.redo)
        self.btn_clear.clicked.connect(self.clear_all)
        self.btn_undo.setEnabled(False)
        self.btn_redo.setEnabled(False)
        self.btn_clear.setEnabled(False)

        row_act = QHBoxLayout()
        for w in [self.btn_undo, self.btn_redo, self.btn_clear]:
            row_act.addWidget(w)

        # Dilution panel
        self.dil_panel = DilutionPanel()

        # Notes
        notes_box = QGroupBox("📝  Σημειώσεις (προαιρετικά)")
        notes_layout = QVBoxLayout(notes_box)
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setPlaceholderText(
            "Sample ID, θρεπτικό υλικό, χρόνος επώασης…"
        )
        self.notes_edit.setMaximumHeight(58)
        self.notes_edit.setStyleSheet(
            "background:#2a2a2a; color:#fff; border:1px solid #555; border-radius:4px;"
        )
        notes_layout.addWidget(self.notes_edit)

        # Save button
        self.btn_save = QPushButton("💾  SAVE ΑΠΟΤΕΛΕΣΜΑ")
        self.btn_save.clicked.connect(self.save)
        self.btn_save.setEnabled(False)
        self.btn_save.setMinimumHeight(42)
        self.btn_save.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        self.btn_save.setStyleSheet(
            "QPushButton{background:#005a9e;border-radius:8px;}"
            "QPushButton:hover{background:#0078d4;}"
            "QPushButton:disabled{background:#2a2a2a;color:#555;}"
        )

        right.addLayout(row_mode)
        right.addWidget(hint)
        right.addWidget(btn_capture)
        right.addLayout(row_act)
        right.addWidget(self.dil_panel)
        right.addWidget(notes_box)
        right.addStretch()
        right.addWidget(self.btn_save)

        right_container = QWidget()
        right_container.setLayout(right)
        right_container.setFixedWidth(400)

        h_split.addLayout(left, stretch=1)
        h_split.addWidget(right_container)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        root.addLayout(h_split)

    # ── Mode ───────────────────────────────────────────────────────────────
    def _set_mode(self, btn_id: int):
        self.edit_label.mode = EditMode.POINT if btn_id == 0 else EditMode.DRAW
        cursor = (
            Qt.CursorShape.ArrowCursor
            if btn_id == 0
            else Qt.CursorShape.CrossCursor
        )
        self.edit_label.setCursor(cursor)

    # ── Capture ────────────────────────────────────────────────────────────
    def capture(self):
        frame = self.get_frame()
        if frame is None:
            QMessageBox.warning(self, "Προσοχή", "Πρώτα ξεκίνα το live video!")
            return

        self.original_image = frame.copy()
        self.colonies = []
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._update_ub()

        # ── FIX: guard against r.boxes being None ─────────────────────────
        results = self.model.predict(
            self.original_image,
            conf=config.conf_threshold,
            imgsz=config.imgsz_capture,
            verbose=False,
        )
        box_sizes = []
        for r in results:
            if r.boxes is None or len(r.boxes) == 0:
                continue
            for box in r.boxes.xyxy:
                x1, y1, x2, y2 = int(box[0]), int(box[1]), int(box[2]), int(box[3])
                bw, bh = x2 - x1, y2 - y1
                box_sizes.append((bw, bh))
                self.colonies.append(Colony((x1 + x2) // 2, (y1 + y2) // 2, bw, bh))

        if box_sizes:
            mw = sorted(bw for bw, _ in box_sizes)[len(box_sizes) // 2]
            mh = sorted(bh for _, bh in box_sizes)[len(box_sizes) // 2]
            self._default_box_size = max(mw, mh)

        self.edit_label.set_original_size(
            self.original_image.shape[1], self.original_image.shape[0]
        )
        self._refresh()
        self.btn_save.setEnabled(True)
        self.btn_clear.setEnabled(True)

        QMessageBox.information(
            self, "Capture",
            f"Βρέθηκαν {len(self.colonies)} αποικίες.\n\n"
            "🖱 Point → κλικ για προσθήκη/διαγραφή\n"
            "⭕ Draw  → κλικ+drag για μεγάλες αποικίες",
        )

    # ── Edit ────────────────────────────────────────────────────────────────
    def _on_point_clicked(self, ix: int, iy: int):
        if self.original_image is None:
            return
        # ── FIX: use Euclidean distance, not Manhattan ─────────────────────
        for c in self.colonies:
            hit_r = max(config.delete_radius, colony_radius(c.bw, c.bh, config.circle_radius) + 4)
            if euclidean_hit_test(c.cx, c.cy, ix, iy, hit_r):
                self._push_undo()
                self.colonies.remove(c)
                self._refresh()
                return
        # Nothing hit → add
        sz = self._default_box_size
        self._push_undo()
        self.colonies.append(Colony(ix, iy, sz, sz))
        self._refresh()

    def _on_circle_drawn(self, ix: int, iy: int, ir: int):
        if self.original_image is None:
            return
        side = ir * 2
        self._push_undo()
        self.colonies.append(Colony(ix, iy, side, side))
        self._refresh()

    # ── Undo / Redo / Clear ────────────────────────────────────────────────
    def _push_undo(self):
        self._undo_stack.append(copy.deepcopy(self.colonies))
        if len(self._undo_stack) > config.max_undo_steps:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._update_ub()

    def undo(self):
        if not self._undo_stack:
            return
        self._redo_stack.append(copy.deepcopy(self.colonies))
        self.colonies = self._undo_stack.pop()
        self._refresh()
        self._update_ub()

    def redo(self):
        if not self._redo_stack:
            return
        self._undo_stack.append(copy.deepcopy(self.colonies))
        self.colonies = self._redo_stack.pop()
        self._refresh()
        self._update_ub()

    def clear_all(self):
        if not self.colonies:
            return
        if QMessageBox.question(
            self, "Καθαρισμός", "Να διαγραφούν όλες οι αποικίες;",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            self._push_undo()
            self.colonies.clear()
            self._refresh()

    def _update_ub(self):
        self.btn_undo.setEnabled(bool(self._undo_stack))
        self.btn_redo.setEnabled(bool(self._redo_stack))

    # ── Refresh display ────────────────────────────────────────────────────
    def _refresh(self):
        if self.original_image is None:
            return
        display = self.original_image.copy()
        col = config.circle_color_detect
        for c in self.colonies:
            # ── FIX: centralised radius logic via colony_radius() ──────────
            r = colony_radius(c.bw, c.bh, config.circle_radius)
            overlay = display.copy()
            cv2.circle(overlay, (c.cx, c.cy), r, col, -1)
            cv2.addWeighted(overlay, 0.18, display, 0.82, 0, display)
            cv2.circle(display, (c.cx, c.cy), r, col, 2)

        n = len(self.colonies)
        # count badge
        badge = f"CFU: {n}"
        (bw, bh), _ = cv2.getTextSize(badge, cv2.FONT_HERSHEY_SIMPLEX, 0.9, 2)
        cv2.rectangle(display, (8, 8), (20 + bw, 20 + bh + 8), (0, 0, 0), -1)
        cv2.putText(display, badge, (14, 14 + bh),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 220, 80), 2, cv2.LINE_AA)

        rgb = cv2.cvtColor(display, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        qt_img = QImage(rgb.data.tobytes(), w, h, w * 3, QImage.Format.Format_RGB888)
        self.edit_label.set_pixmap(QPixmap.fromImage(qt_img))
        self.count_label.setText(f"Αποικίες: {n}")
        self.dil_panel.update_count(n)

    # ── Save ───────────────────────────────────────────────────────────────
    def save(self):
        if self.original_image is None:
            return

        count  = len(self.colonies)
        d      = self.dil_panel.get_dilution_factor()
        v      = self.dil_panel.get_volume_ml()
        stem   = datetime.now().strftime("%Y%m%d_%H%M%S")
        folder = Path(config.history_folder)
        ih, iw = self.original_image.shape[:2]

        orig_path   = folder / f"orig_{stem}.jpg"
        marked_path = folder / f"marked_{stem}.jpg"
        label_path  = folder / f"orig_{stem}.txt"

        # Save original
        cv2.imwrite(str(orig_path), self.original_image)

        # Save annotated (use circle_color_save for the final export)
        marked = self.original_image.copy()
        for c in self.colonies:
            # ── FIX: centralised radius ────────────────────────────────────
            r = colony_radius(c.bw, c.bh, config.circle_radius)
            cv2.circle(marked, (c.cx, c.cy), r, config.circle_color_save, 3)
        cv2.imwrite(str(marked_path), marked)

        # YOLO label file
        with open(label_path, "w", encoding="utf-8") as f:
            for c in self.colonies:
                f.write(c.to_yolo(iw, ih) + "\n")

        # Copy to training_data subfolder
        ti = folder / "training_data" / "images"
        tl = folder / "training_data" / "labels"
        ti.mkdir(parents=True, exist_ok=True)
        tl.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(orig_path),  ti / orig_path.name)
        shutil.copy2(str(label_path), tl / label_path.name)

        yaml = folder / "training_data" / "dataset.yaml"
        if not yaml.exists():
            yaml.write_text(
                f"path: {(folder / 'training_data').resolve()}\n"
                "train: images\nval: images\n\nnc: 1\nnames:\n  0: colony\n",
                encoding="utf-8",
            )

        notes = self.notes_edit.toPlainText().strip().replace("\n", " ")

        # ── FIX: updated db.append() call with dilution args (v2 schema) ──
        if self.db.append(count, d, v, orig_path.name, marked_path.name, notes):
            # Persist dilution settings for next session
            config.dilution_index = self.dil_panel.combo_dil.currentIndex()
            config.volume_ml      = v
            config.save()

            self.btn_save.setEnabled(False)
            self.notes_edit.clear()

            cfu_per_ml = self.dil_panel.get_cfu_per_ml()
            sci = (
                f"{cfu_per_ml:.2e}".replace("e+0", "×10^").replace("e+", "×10^")
                if cfu_per_ml else "N/A"
            )
            QMessageBox.information(
                self, "✅ Αποθηκεύτηκε",
                f"CFU = {count}\n"
                f"CFU/mL = {sci}\n"
                f"Dilution: {self.dil_panel.combo_dil.currentText()}\n"
                f"Volume: {v} mL\n\n"
                f"📄 {label_path.name}\n"
                f"🗂 {ti.parent.resolve()}",
            )
        else:
            QMessageBox.critical(self, "Σφάλμα", "Αποτυχία εγγραφής στο CSV!")

    # ── Properties (used by app.py / other tabs) ───────────────────────────
    @property
    def image(self):
        return self.original_image

    @property
    def colony_count(self):
        return len(self.colonies)
