"""
threads.py — Background YOLO detection thread
• Never blocks the UI
• Safe start/stop lifecycle
• Emits result_ready(results, frame) signal
"""

import logging
from typing import Optional
import numpy as np
from PyQt5.QtCore import QThread, pyqtSignal

logger = logging.getLogger(__name__)


class DetectionThread(QThread):
    result_ready = pyqtSignal(object, np.ndarray)   # (ultralytics Results list, frame)
    error_occurred = pyqtSignal(str)                 # error message

    def __init__(self, model, parent=None):
        super().__init__(parent)
        self.model = model
        self._frame: Optional[np.ndarray] = None
        self._conf: float = 0.25
        self._imgsz: int = 640

    # ── public API ───────────────────────────────────────────────────────────
    def run_on(self, frame: np.ndarray, conf: float, imgsz: int):
        """Queue a frame for detection. Safe to call while thread may be running."""
        if self.isRunning():
            return  # already busy — caller holds the mutex flag
        self._frame = frame.copy()
        self._conf = conf
        self._imgsz = imgsz
        self.start()

    # ── QThread ──────────────────────────────────────────────────────────────
    def run(self):
        if self._frame is None:
            return
        try:
            results = self.model.predict(
                self._frame, conf=self._conf, imgsz=self._imgsz, verbose=False
            )
            self.result_ready.emit(results, self._frame)
        except Exception as e:
            logger.error("Detection error: %s", e)
            self.error_occurred.emit(str(e))

    def stop(self):
        """Graceful shutdown — call before app exit."""
        self.quit()
        self.wait(3000)  # wait up to 3 s
