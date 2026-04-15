"""
widgets/live_tab.py — Tab 1: Live camera + real-time YOLO detection

Fixes vs original:
  • BUG: r.boxes.xyxy without None check → AttributeError crash when
    YOLO returns 0 detections (r.boxes is None in that case)
  No other changes — all original behaviour preserved.
"""

import cv2
import logging
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QMessageBox,
)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QImage, QPixmap

from config import config
from threads import DetectionThread
from utils.image_utils import ResizableImageLabel

logger = logging.getLogger(__name__)


class LiveTab(QWidget):
    def __init__(self, det_thread: DetectionThread, parent=None):
        super().__init__(parent)
        self.det_thread = det_thread
        self.cap        = None
        self.current_frame    = None
        self.detecting        = False
        self._annotated_frame = None

        self._build_ui()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_frame)

        self.det_thread.result_ready.connect(self._on_detection)
        self.det_thread.error_occurred.connect(self._on_det_error)

    # ── UI ──────────────────────────────────────────────────────────────────
    def _build_ui(self):
        layout = QVBoxLayout(self)

        self.video_label = ResizableImageLabel("Πάτα ▶ ΞΕΚΙΝΑ για live video")
        self.video_label.setStyleSheet(
            "background-color:#000; font-size:18px; color:#fff;"
        )

        self.count_label = QLabel("CFU (live): —")
        self.count_label.setStyleSheet(
            "font-size:24px; color:#00ff88; font-weight:bold;"
        )
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        btn_start = QPushButton("▶  ΞΕΚΙΝΑ LIVE")
        btn_start.clicked.connect(self.start)
        btn_stop = QPushButton("⏹  ΣΤΑΜΑΤΑ")
        btn_stop.clicked.connect(self.stop)

        h = QHBoxLayout()
        h.addWidget(btn_start)
        h.addWidget(btn_stop)

        layout.addWidget(self.video_label, stretch=1)
        layout.addWidget(self.count_label)
        layout.addLayout(h)

    # ── Camera ──────────────────────────────────────────────────────────────
    def start(self):
        if self.cap is None:
            self.cap = cv2.VideoCapture(config.camera_index)
            if not self.cap.isOpened():
                QMessageBox.critical(self, "Κάμερα", "Δεν βρέθηκε κάμερα!")
                self.cap = None
                return
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH,  config.camera_width)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.camera_height)
        self.timer.start(config.fps_display)

    def stop(self):
        self.timer.stop()
        if self.cap:
            self.cap.release()
            self.cap = None
        self.video_label.setText("Live σταμάτησε.")
        self.current_frame = None

    # ── Frame loop ───────────────────────────────────────────────────────────
    def _update_frame(self):
        if not self.cap:
            return
        ret, frame = self.cap.read()
        if not ret:
            logger.warning("Camera read failed")
            return
        self.current_frame = frame.copy()

        if not self.detecting and not self.det_thread.isRunning():
            self.detecting = True
            self.det_thread.run_on(frame, config.conf_threshold, config.imgsz_live)

        display = self._annotated_frame if self._annotated_frame is not None else frame
        rgb = cv2.cvtColor(display, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        qt_img = QImage(rgb.data.tobytes(), w, h, w * 3, QImage.Format.Format_RGB888)
        self.video_label.set_pixmap(QPixmap.fromImage(qt_img))

    # ── Detection callback ───────────────────────────────────────────────────
    def _on_detection(self, results, frame):
        self.detecting = False
        count    = 0
        annotated = frame.copy()

        for r in results:
            # ── FIX: guard against r.boxes being None ─────────────────────
            if r.boxes is None or len(r.boxes) == 0:
                continue
            for box in r.boxes.xyxy:
                count += 1
                x1, y1, x2, y2 = map(int, box)
                cx = (x1 + x2) // 2
                cy = (y1 + y2) // 2
                radius = max(10, (x2 - x1 + y2 - y1) // 4)

                overlay = annotated.copy()
                cv2.circle(overlay, (cx, cy), radius, (0, 255, 80), -1)
                cv2.addWeighted(overlay, 0.20, annotated, 0.80, 0, annotated)
                cv2.circle(annotated, (cx, cy), radius, (0, 255, 80), 2)

                label = str(count)
                (tw, th), _ = cv2.getTextSize(
                    label, cv2.FONT_HERSHEY_SIMPLEX, 0.4, 1
                )
                cv2.putText(
                    annotated, label,
                    (cx - tw // 2, cy + th // 2),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1, cv2.LINE_AA,
                )

        # CFU badge
        badge = f"CFU: {count}"
        (bw, bh), _ = cv2.getTextSize(badge, cv2.FONT_HERSHEY_SIMPLEX, 0.9, 2)
        cv2.rectangle(annotated, (8, 8), (20 + bw, 20 + bh), (0, 0, 0), -1)
        cv2.putText(
            annotated, badge, (14, 14 + bh),
            cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 80), 2, cv2.LINE_AA,
        )

        self._annotated_frame = annotated
        self.count_label.setText(f"CFU (live): {count}")

    def _on_det_error(self, msg: str):
        self.detecting = False
        logger.error("Detection error: %s", msg)

    # ── Lifecycle ─────────────────────────────────────────────────────────────
    def cleanup(self):
        self.timer.stop()
        if self.cap:
            self.cap.release()
            self.cap = None
