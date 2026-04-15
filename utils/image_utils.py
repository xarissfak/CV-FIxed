"""
utils/image_utils.py — Reusable image helpers for CFU Counter Pro

Changes vs original:
  + euclidean_hit_test()  — correct circular hit-test (fixes manhattanLength bug)
  + colony_radius()       — centralises the radius-from-colony-size logic
  No breaking changes; all original names preserved.
"""

import math
import cv2
import numpy as np
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QSizePolicy


# ══════════════════════════════════════════════════════════════════════════════
#  ResizableImageLabel
# ══════════════════════════════════════════════════════════════════════════════

class ResizableImageLabel(QLabel):
    """
    QLabel that always scales its pixmap to fill available space while keeping
    aspect ratio.  Redraws automatically on window resize.
    """
    def __init__(self, placeholder: str = "", parent=None):
        super().__init__(placeholder, parent)
        self._source_pixmap: QPixmap | None = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(1, 1)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )

    def set_pixmap(self, pixmap: QPixmap):
        """Store the full-resolution pixmap and immediately redraw."""
        self._source_pixmap = pixmap
        self._redraw()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._redraw()

    def _redraw(self):
        if self._source_pixmap is None:
            return
        scaled = self._source_pixmap.scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        super().setPixmap(scaled)


# ══════════════════════════════════════════════════════════════════════════════
#  Frame conversion
# ══════════════════════════════════════════════════════════════════════════════

def frame_to_pixmap(
    frame: np.ndarray,
    target_size,
    smooth: bool = False,
) -> QPixmap:
    """Convert a BGR numpy frame to a scaled QPixmap."""
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    qt_img = QImage(rgb.data.tobytes(), w, h, w * 3, QImage.Format.Format_RGB888)
    transform = (
        Qt.TransformationMode.SmoothTransformation
        if smooth
        else Qt.TransformationMode.FastTransformation
    )
    return QPixmap.fromImage(qt_img).scaled(
        target_size,
        Qt.AspectRatioMode.KeepAspectRatio,
        transform,
    )


# ══════════════════════════════════════════════════════════════════════════════
#  Coordinate mapping
# ══════════════════════════════════════════════════════════════════════════════

def compute_scale_offset(orig_w: int, orig_h: int, label_w: int, label_h: int):
    """
    Return (scale, offset_x, offset_y) for a KeepAspectRatio-scaled image
    displayed inside a QLabel of size (label_w × label_h).
    """
    scale = min(label_w / orig_w, label_h / orig_h)
    sw    = int(orig_w * scale)
    sh    = int(orig_h * scale)
    ox    = (label_w - sw) // 2
    oy    = (label_h - sh) // 2
    return scale, ox, oy


def window_to_image_coords(
    win_x: int,  win_y: int,
    label_origin_x: int, label_origin_y: int,
    label_w: int, label_h: int,
    orig_w: int,  orig_h: int,
):
    """
    Convert label-local click coordinates to original image pixel coordinates.
    Returns (img_x, img_y) or None if click is outside the image area.
    """
    scale, ox, oy = compute_scale_offset(orig_w, orig_h, label_w, label_h)
    abs_ox = label_origin_x + ox
    abs_oy = label_origin_y + oy
    sw     = int(orig_w * scale)
    sh     = int(orig_h * scale)

    if not (abs_ox <= win_x <= abs_ox + sw and abs_oy <= win_y <= abs_oy + sh):
        return None

    img_x = int((win_x - abs_ox) / scale)
    img_y = int((win_y - abs_oy) / scale)
    return img_x, img_y


# ══════════════════════════════════════════════════════════════════════════════
#  Hit-testing  (NEW — fixes the manhattanLength bug in capture_tab)
# ══════════════════════════════════════════════════════════════════════════════

def euclidean_hit_test(ax: int, ay: int, bx: int, by: int, radius: int) -> bool:
    """
    Return True if point (bx, by) is within `radius` pixels of (ax, ay).
    Uses correct Euclidean distance (not Manhattan approximation).
    """
    return (ax - bx) ** 2 + (ay - by) ** 2 <= radius ** 2


# ══════════════════════════════════════════════════════════════════════════════
#  Colony drawing helper
# ══════════════════════════════════════════════════════════════════════════════

def colony_radius(bw: int, bh: int, default_radius: int) -> int:
    """
    Derive a display radius from a bounding box (or fall back to default_radius).
    Centralises the logic that was duplicated in _refresh() and save().
    """
    r = max(bw, bh) // 2
    return r if r > 4 else default_radius
