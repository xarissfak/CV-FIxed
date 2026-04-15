"""
config.py — Central configuration for CFU Counter Pro
All tuneable parameters live here. SettingsTab writes back at runtime.

Changes vs original:
  + dilution_index, volume_ml  — dilution factor calculator defaults
  + pdf_lab_name, pdf_operator — PDF report metadata
  + save() now has try/except so a permissions error never crashes the app
"""

from dataclasses import dataclass
from pathlib import Path
import json

SETTINGS_FILE = Path("cfu_settings.json")

# ── Dilution presets (label → float value) ───────────────────────────────
DILUTION_LABELS = [
    "10⁻¹  (1 : 10)",
    "10⁻²  (1 : 100)",
    "10⁻³  (1 : 1 000)",
    "10⁻⁴  (1 : 10 000)",
    "10⁻⁵  (1 : 100 000)",
    "10⁻⁶  (1 : 1 000 000)",
]
DILUTION_VALUES = [0.1, 0.01, 0.001, 0.0001, 0.00001, 0.000001]

# ── Validity range (standard microbiology) ───────────────────────────────
CFU_MIN_VALID = 30
CFU_MAX_VALID = 300


@dataclass
class AppConfig:
    # ── Detection ────────────────────────────────────────────────────────
    conf_threshold: float = 0.25
    imgsz_live:     int   = 640
    imgsz_capture:  int   = 1280
    model_path:     str   = "best.pt"

    # ── Editing ──────────────────────────────────────────────────────────
    circle_radius:        int   = 22
    delete_radius:        int   = 30
    circle_color_detect:  tuple = (0, 80, 255)   # BGR — blue  (AI detected)
    circle_color_save:    tuple = (0, 220, 0)     # BGR — green (saved)

    # ── Camera ───────────────────────────────────────────────────────────
    camera_index:  int = 0
    camera_width:  int = 1280
    camera_height: int = 720
    fps_display:   int = 60       # QTimer interval ms

    # ── Storage ──────────────────────────────────────────────────────────
    history_folder: str = "cfu_history"

    # ── Undo/Redo ────────────────────────────────────────────────────────
    max_undo_steps: int = 50

    # ── Dilution Factor Calculator ───────────────────────────────────────
    dilution_index: int   = 2      # default: 10⁻³ (index 2 in DILUTION_VALUES)
    volume_ml:      float = 0.1    # plated volume in mL

    # ── PDF Report metadata ──────────────────────────────────────────────
    pdf_lab_name: str = "Laboratory"
    pdf_operator: str = ""

    # ── Convenience properties ───────────────────────────────────────────
    @property
    def dilution_factor(self) -> float:
        idx = max(0, min(self.dilution_index, len(DILUTION_VALUES) - 1))
        return DILUTION_VALUES[idx]

    @property
    def dilution_label(self) -> str:
        idx = max(0, min(self.dilution_index, len(DILUTION_LABELS) - 1))
        return DILUTION_LABELS[idx]

    # ── Persistence ──────────────────────────────────────────────────────
    def save(self):
        data = {
            "conf_threshold":  self.conf_threshold,
            "imgsz_live":      self.imgsz_live,
            "imgsz_capture":   self.imgsz_capture,
            "model_path":      self.model_path,
            "circle_radius":   self.circle_radius,
            "delete_radius":   self.delete_radius,
            "camera_index":    self.camera_index,
            "camera_width":    self.camera_width,
            "camera_height":   self.camera_height,
            "fps_display":     self.fps_display,
            "history_folder":  self.history_folder,
            "max_undo_steps":  self.max_undo_steps,
            "dilution_index":  self.dilution_index,
            "volume_ml":       self.volume_ml,
            "pdf_lab_name":    self.pdf_lab_name,
            "pdf_operator":    self.pdf_operator,
        }
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError as e:
            import logging
            logging.getLogger(__name__).error("Cannot save settings: %s", e)

    @classmethod
    def load(cls) -> "AppConfig":
        cfg = cls()
        if not SETTINGS_FILE.exists():
            return cfg
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            for k, v in data.items():
                if hasattr(cfg, k):
                    setattr(cfg, k, v)
        except Exception:
            pass   # fall back to defaults silently
        return cfg


# Singleton used app-wide
config = AppConfig.load()
