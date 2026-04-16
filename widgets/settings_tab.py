"""
widgets/settings_tab.py — Tab 4: Live-editable application settings

Fixes vs original:
  • BUG: _reset() only updated the UI widgets but never wrote back to
    the config object — now it calls _save() after resetting widgets.
  • NEW: Dilution group — default dilution index + volume_ml
  • NEW: PDF/Export group — lab name + operator
"""

import logging
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QScrollArea, QFormLayout, QGroupBox,
    QDoubleSpinBox, QSpinBox, QPushButton, QLabel,
    QLineEdit, QMessageBox, QHBoxLayout, QFileDialog, QComboBox,
)
from PyQt5.QtCore import Qt

from config import config, DILUTION_LABELS, AppConfig

logger = logging.getLogger(__name__)


class SettingsTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()

    # ── UI ─────────────────────────────────────────────────────────────────
    def _build_ui(self):
        # Wrap everything in a scroll area so it works on small screens
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea{border:none;}")

        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setAlignment(Qt.AlignTop)
        layout.setSpacing(12)

        grp_style = (
            "QGroupBox { font-size:13px; font-weight:bold; color:#0af; "
            "border:1px solid #333; border-radius:6px; "
            "margin-top:8px; padding:8px; }"
        )

        # ── Detection ──────────────────────────────────────────────────────
        grp_det  = QGroupBox("🔍  Detection")
        grp_det.setStyleSheet(grp_style)
        form_det = QFormLayout(grp_det)

        self.spin_conf = QDoubleSpinBox()
        self.spin_conf.setRange(0.01, 0.99)
        self.spin_conf.setSingleStep(0.05)
        self.spin_conf.setDecimals(2)
        self.spin_conf.setValue(config.conf_threshold)
        form_det.addRow("Confidence threshold:", self.spin_conf)

        self.spin_imgsz_live = QSpinBox()
        self.spin_imgsz_live.setRange(320, 1280)
        self.spin_imgsz_live.setSingleStep(32)
        self.spin_imgsz_live.setValue(config.imgsz_live)
        form_det.addRow("Image size (live):", self.spin_imgsz_live)

        self.spin_imgsz_cap = QSpinBox()
        self.spin_imgsz_cap.setRange(320, 1280)
        self.spin_imgsz_cap.setSingleStep(32)
        self.spin_imgsz_cap.setValue(config.imgsz_capture)
        form_det.addRow("Image size (capture):", self.spin_imgsz_cap)

        self.edit_model = QLineEdit(config.model_path)
        btn_browse = QPushButton("…")
        btn_browse.setMaximumWidth(40)
        btn_browse.clicked.connect(self._browse_model)
        row_model = QHBoxLayout()
        row_model.addWidget(self.edit_model)
        row_model.addWidget(btn_browse)
        form_det.addRow("Model (.pt):", row_model)

        # ── Editing ────────────────────────────────────────────────────────
        grp_edit  = QGroupBox("✏️  Editing")
        grp_edit.setStyleSheet(grp_style)
        form_edit = QFormLayout(grp_edit)

        self.spin_radius = QSpinBox()
        self.spin_radius.setRange(5, 80)
        self.spin_radius.setValue(config.circle_radius)
        form_edit.addRow("Ακτίνα κύκλου (px):", self.spin_radius)

        self.spin_del_radius = QSpinBox()
        self.spin_del_radius.setRange(5, 100)
        self.spin_del_radius.setValue(config.delete_radius)
        form_edit.addRow("Ακτίνα διαγραφής (px):", self.spin_del_radius)

        self.spin_undo = QSpinBox()
        self.spin_undo.setRange(5, 200)
        self.spin_undo.setValue(config.max_undo_steps)
        form_edit.addRow("Μέγιστα Undo βήματα:", self.spin_undo)

        # ── Camera ─────────────────────────────────────────────────────────
        grp_cam  = QGroupBox("📷  Κάμερα")
        grp_cam.setStyleSheet(grp_style)
        form_cam = QFormLayout(grp_cam)

        # Camera selector row: combo + refresh button
        self.combo_cam = QComboBox()
        self.combo_cam.setMinimumWidth(220)
        btn_refresh_cam = QPushButton("🔄")
        btn_refresh_cam.setMaximumWidth(36)
        btn_refresh_cam.setToolTip("Ανίχνευση διαθέσιμων καμερών")
        btn_refresh_cam.clicked.connect(self._detect_cameras)
        row_cam = QHBoxLayout()
        row_cam.addWidget(self.combo_cam)
        row_cam.addWidget(btn_refresh_cam)
        form_cam.addRow("Κάμερα:", row_cam)

        # Populate on startup
        self._detect_cameras(silent=True)

        self.spin_cam_w = QSpinBox()
        self.spin_cam_w.setRange(320, 3840)
        self.spin_cam_w.setSingleStep(160)
        self.spin_cam_w.setValue(config.camera_width)
        form_cam.addRow("Πλάτος (px):", self.spin_cam_w)

        self.spin_cam_h = QSpinBox()
        self.spin_cam_h.setRange(240, 2160)
        self.spin_cam_h.setSingleStep(120)
        self.spin_cam_h.setValue(config.camera_height)
        form_cam.addRow("Ύψος (px):", self.spin_cam_h)

        self.spin_fps = QSpinBox()
        self.spin_fps.setRange(16, 200)
        self.spin_fps.setValue(config.fps_display)
        form_cam.addRow("Timer interval (ms):", self.spin_fps)

        # ── Storage ────────────────────────────────────────────────────────
        grp_store  = QGroupBox("💾  Αποθήκευση")
        grp_store.setStyleSheet(grp_style)
        form_store = QFormLayout(grp_store)

        self.edit_folder = QLineEdit(config.history_folder)
        form_store.addRow("Φάκελος αποτελεσμάτων:", self.edit_folder)

        # ── NEW: Dilution defaults ─────────────────────────────────────────
        grp_dil  = QGroupBox("🧮  Dilution Factor — Προεπιλογές")
        grp_dil.setStyleSheet(grp_style)
        form_dil = QFormLayout(grp_dil)

        self.combo_dil = QComboBox()
        self.combo_dil.addItems(DILUTION_LABELS)
        self.combo_dil.setCurrentIndex(config.dilution_index)
        form_dil.addRow("Προεπιλεγμένη αραίωση:", self.combo_dil)

        self.spin_vol = QDoubleSpinBox()
        self.spin_vol.setRange(0.001, 1.0)
        self.spin_vol.setSingleStep(0.05)
        self.spin_vol.setDecimals(3)
        self.spin_vol.setValue(config.volume_ml)
        form_dil.addRow("Όγκος επίστρωσης (mL):", self.spin_vol)

        dil_info = QLabel(
            "CFU/mL = N / (D × V)   |   Έγκυρο εύρος: 30–300 CFU/τρυβλίο"
        )
        dil_info.setStyleSheet("color:#666; font-size:10px;")
        form_dil.addRow("", dil_info)

        # ── NEW: PDF/Export metadata ───────────────────────────────────────
        grp_pdf  = QGroupBox("📄  PDF Report")
        grp_pdf.setStyleSheet(grp_style)
        form_pdf = QFormLayout(grp_pdf)

        self.edit_lab  = QLineEdit(config.pdf_lab_name)
        self.edit_op   = QLineEdit(config.pdf_operator)
        form_pdf.addRow("Εργαστήριο:", self.edit_lab)
        form_pdf.addRow("Χειριστής:",  self.edit_op)

        # ── Buttons ────────────────────────────────────────────────────────
        btn_save = QPushButton("💾  Αποθήκευση ρυθμίσεων")
        btn_save.clicked.connect(self._save)
        btn_save.setMinimumHeight(38)

        # ── FIX: _reset now calls _save() so config is actually updated ────
        btn_reset = QPushButton("↺  Επαναφορά defaults")
        btn_reset.clicked.connect(self._reset)
        btn_reset.setMinimumHeight(38)

        row_btns = QHBoxLayout()
        row_btns.addWidget(btn_save)
        row_btns.addWidget(btn_reset)

        note = QLabel(
            "⚠️  Ορισμένες αλλαγές (κάμερα, model) ισχύουν μετά "
            "από επανεκκίνηση του live video."
        )
        note.setStyleSheet("color:#fa0; font-size:11px;")
        note.setAlignment(Qt.AlignCenter)
        note.setWordWrap(True)

        for grp in [grp_det, grp_edit, grp_cam, grp_store, grp_dil, grp_pdf]:
            layout.addWidget(grp)
        layout.addWidget(note)
        layout.addLayout(row_btns)

        scroll.setWidget(inner)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    # ── Helpers ─────────────────────────────────────────────────────────────
    def _detect_cameras(self, silent=False):
        """Scan camera indices 0-9, populate combo with found devices."""
        import cv2
        from PyQt5.QtWidgets import QApplication

        prev_index = self.combo_cam.currentData()

        QApplication.setOverrideCursor(Qt.WaitCursor)
        found = []
        for idx in range(3):
            cap = cv2.VideoCapture(idx)
            if cap.isOpened():
                # Try to read a frame to confirm it's real
                ok, _ = cap.read()
                if ok:
                    found.append(idx)
            cap.release()
        QApplication.restoreOverrideCursor()

        self.combo_cam.clear()
        if found:
            for idx in found:
                label = f"Camera {idx}"
                if idx == 0:
                    label += "  (built-in / default)"
                self.combo_cam.addItem(label, userData=idx)
            # Restore previously selected index if still available
            restored = False
            for i in range(self.combo_cam.count()):
                if self.combo_cam.itemData(i) == (prev_index or config.camera_index):
                    self.combo_cam.setCurrentIndex(i)
                    restored = True
                    break
            if not restored:
                self.combo_cam.setCurrentIndex(0)
        else:
            self.combo_cam.addItem("Καμία κάμερα δεν βρέθηκε", userData=0)

        if not silent:
            msg = (
                f"Βρέθηκαν {len(found)} κάμερα(ες): {found}"
                if found else
                "Δεν βρέθηκε καμία κάμερα."
            )
            QMessageBox.information(self, "Ανίχνευση καμερών", msg)


    def _browse_model(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Επιλογή model",
            "",
            "Models (*.pt *.onnx)"
        )
        if path:
            self.edit_model.setText(path)




    def _save(self):
        config.conf_threshold  = self.spin_conf.value()
        config.imgsz_live      = self.spin_imgsz_live.value()
        config.imgsz_capture   = self.spin_imgsz_cap.value()
        config.model_path      = self.edit_model.text().strip()
        config.circle_radius   = self.spin_radius.value()
        config.delete_radius   = self.spin_del_radius.value()
        config.max_undo_steps  = self.spin_undo.value()
        config.camera_index    = self.combo_cam.currentData() if self.combo_cam.currentData() is not None else 0
        config.camera_width    = self.spin_cam_w.value()
        config.camera_height   = self.spin_cam_h.value()
        config.fps_display     = self.spin_fps.value()
        config.history_folder  = self.edit_folder.text().strip()
        # NEW fields
        config.dilution_index  = self.combo_dil.currentIndex()
        config.volume_ml       = self.spin_vol.value()
        config.pdf_lab_name    = self.edit_lab.text().strip()
        config.pdf_operator    = self.edit_op.text().strip()
        config.save()
        QMessageBox.information(self, "Settings", "Ρυθμίσεις αποθηκεύτηκαν ✅")

    def _reset(self):
        """
        Reset all widgets to factory defaults AND write them to config.
        FIX: original only updated the widgets, never the config object.
        """
        defaults = AppConfig()
        # Update widgets
        self.spin_conf.setValue(defaults.conf_threshold)
        self.spin_imgsz_live.setValue(defaults.imgsz_live)
        self.spin_imgsz_cap.setValue(defaults.imgsz_capture)
        self.edit_model.setText(defaults.model_path)
        self.spin_radius.setValue(defaults.circle_radius)
        self.spin_del_radius.setValue(defaults.delete_radius)
        self.spin_undo.setValue(defaults.max_undo_steps)
        self._detect_cameras(silent=True)
        # select default index in combo
        for i in range(self.combo_cam.count()):
            if self.combo_cam.itemData(i) == defaults.camera_index:
                self.combo_cam.setCurrentIndex(i)
                break
        self.spin_cam_w.setValue(defaults.camera_width)
        self.spin_cam_h.setValue(defaults.camera_height)
        self.spin_fps.setValue(defaults.fps_display)
        self.edit_folder.setText(defaults.history_folder)
        self.combo_dil.setCurrentIndex(defaults.dilution_index)
        self.spin_vol.setValue(defaults.volume_ml)
        self.edit_lab.setText(defaults.pdf_lab_name)
        self.edit_op.setText(defaults.pdf_operator)
        # ── FIX: persist the reset values immediately ──────────────────────
        self._save()
