"""Three-column Darkroom Studio with local AI filters and split preview."""

from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
from typing import TypedDict

import cv2
import numpy as np
from PySide6.QtCore import Qt, QPointF, QRect, QRectF, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QFileDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QProgressBar, QScrollArea, QSlider, QTabWidget, QVBoxLayout, QWidget,
)

from core.ai_enhancer import AIEnhancer, recover_highlights_selective
from core.analyzer import IMAGE_SUFFIXES
from core.image_processor import ImageProcessor, SLIDERS
from core.security_guard import SecurityGuard
from .common import HoverCard, image_to_qimage, page_header, start_worker

class FilterPreset(TypedDict):
    sliders: dict[str, float]
    curve_gamma: float
    shadow_tint: tuple[float, float, float]
    highlight_tint: tuple[float, float, float]


class EditState(TypedDict):
    preview_image: np.ndarray
    pipeline: list[tuple[str, tuple[int, int] | None]]
    preset: FilterPreset | None
    adjustments: dict[str, float]


FILTERS: dict[str, FilterPreset] = {
    "Tokyo Cyber Night": {
        "sliders": {"Exposure": -0.2, "Contrast": 24, "Vibrance": 18, "Saturation": 8},
        "curve_gamma": 0.88, "shadow_tint": (18, 19, 8), "highlight_tint": (15, -7, 18),
    },
    "Kyoto Film (Jepang)": {
        "sliders": {"Contrast": -8, "Saturation": -9, "Shadows": 12},
        "curve_gamma": 1.04, "shadow_tint": (10, 12, 1), "highlight_tint": (-2, 5, 13),
    },
    "Fuji Classic Chrome": {
        "sliders": {"Contrast": 14, "Saturation": -10, "Highlights": -8},
        "curve_gamma": 0.98, "shadow_tint": (3, 5, 8), "highlight_tint": (-2, 1, 5),
    },
    "Sakura Soft Pastel": {
        "sliders": {"Exposure": 0.25, "Contrast": -18, "Saturation": -5, "Shadows": 12},
        "curve_gamma": 0.9, "shadow_tint": (3, 0, 3), "highlight_tint": (8, 2, 8),
    },
    "Midnight Street": {
        "sliders": {"Exposure": -0.45, "Contrast": 30, "Blacks": -12, "Vignette": 20},
        "curve_gamma": 1.12, "shadow_tint": (12, 8, 2), "highlight_tint": (1, 3, 7),
    },
    "Golden Sunset": {
        "sliders": {"Temp": 22, "Vibrance": 16, "Highlights": 8, "Shadows": 8},
        "curve_gamma": 0.94, "shadow_tint": (0, 5, 8), "highlight_tint": (-4, 8, 18),
    },
    "Teal & Orange Pro": {
        "sliders": {"Contrast": 18, "Vibrance": 12, "Saturation": 5},
        "curve_gamma": 0.96, "shadow_tint": (16, 13, -3), "highlight_tint": (-4, 3, 16),
    },
    "Monochrome Noir": {
        "sliders": {"Saturation": -100, "Contrast": 30, "Clarity": 14},
        "curve_gamma": 0.92, "shadow_tint": (0, 0, 0), "highlight_tint": (0, 0, 0),
    },
}

CONTROL_GROUPS = {
    "Basic": ("Exposure", "Contrast", "Highlights", "Shadows", "Whites", "Blacks"),
    "Warna": ("Temp", "Tint", "Vibrance", "Saturation"),
    "Detail & Efek": ("Clarity", "Sharpness", "Denoise", "Vignette", "Dehaze"),
}

SLIDER_LABELS = {
    "Exposure": "Eksposur", "Contrast": "Kontras", "Highlights": "Sorotan",
    "Shadows": "Bayangan", "Whites": "Putih", "Blacks": "Hitam",
    "Temp": "Suhu", "Tint": "Corak", "Vibrance": "Vibrance",
    "Saturation": "Saturasi", "Clarity": "Kejelasan", "Sharpness": "Ketajaman",
    "Denoise": "Reduksi Noise", "Vignette": "Vignette", "Dehaze": "Hapus Kabut",
}


class HistogramWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(100)
        self.histograms = None

    def set_histograms(self, histograms):
        self.histograms = histograms
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.histograms:
            painter.setPen(Qt.GlobalColor.gray)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Histogram RGB")
            return
        colors = (Qt.GlobalColor.red, Qt.GlobalColor.green, Qt.GlobalColor.blue)
        for histogram, color in zip(self.histograms, colors):
            maximum = max(float(np.max(histogram)), 1.0)
            path = QPainterPath()
            for index, value in enumerate(histogram):
                point = QPointF(index * (self.width() - 1) / (len(histogram) - 1),
                                self.height() - 4 - float(value) / maximum * (self.height() - 8))
                if index == 0:
                    path.moveTo(point)
                else:
                    path.lineTo(point)
            painter.setPen(QPen(color, 1.5))
            painter.drawPath(path)


class BeforeAfterCanvas(QWidget):
    splitChanged = Signal(int)
    filesDropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 400)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.before = QPixmap()
        self.after = QPixmap()
        self.split = 50
        self.zoom = 1.0
        self.fit = True
        self.comparison_enabled = True
        self._display_rect = QRect()

    def set_images(self, before, after):
        self.before, self.after = before, after
        self.update()

    def set_split(self, value: int):
        self.split = value
        self.update()

    def set_comparison_enabled(self, enabled: bool):
        self.comparison_enabled = enabled
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), Qt.GlobalColor.black)
        if self.after.isNull():
            painter.setPen(Qt.GlobalColor.gray)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Pilih foto untuk mulai mengedit")
            return
        target = self.rect().adjusted(12, 12, -12, -12)
        if not self.fit:
            target = QRect(0, 0, max(1, round(self.after.width() * self.zoom)),
                           max(1, round(self.after.height() * self.zoom)))
            target.moveCenter(self.rect().center())
        fitted = self.after.size().scaled(target.size(), Qt.AspectRatioMode.KeepAspectRatio)
        image_rect = target
        image_rect.setSize(fitted)
        image_rect.moveCenter(target.center())
        self._display_rect = image_rect
        painter.drawPixmap(image_rect, self.after)
        divider_x = image_rect.left() + round(image_rect.width() * self.split / 100)
        if self.comparison_enabled and not self.before.isNull():
            painter.save()
            painter.setClipRect(image_rect.left(), image_rect.top(),
                                max(0, divider_x - image_rect.left()), image_rect.height())
            painter.drawPixmap(image_rect, self.before)
            painter.restore()
        if self.comparison_enabled and not self.before.isNull():
            painter.setPen(QPen(QColor(0, 0, 0, 210), 9))
            painter.drawLine(divider_x, image_rect.top(), divider_x, image_rect.bottom())
            painter.setPen(QPen(QColor("#38BDF8"), 3))
            painter.drawLine(divider_x, image_rect.top(), divider_x, image_rect.bottom())

            handle = QRectF(divider_x - 16, image_rect.center().y() - 16, 32, 32)
            painter.setPen(QPen(QColor("#38BDF8"), 2))
            painter.setBrush(QColor(7, 12, 22, 235))
            painter.drawEllipse(handle)
            painter.setPen(QColor("#E0F7FF"))
            painter.drawText(handle, Qt.AlignmentFlag.AlignCenter, "◀ ▶")
            self._draw_badge(painter, image_rect.left() + 12, image_rect.top() + 12,
                             "SEBELUM (ASLI)")
            badge_width = painter.fontMetrics().horizontalAdvance("SESUDAH (EDIT)") + 20
            self._draw_badge(painter, image_rect.right() - badge_width - 12,
                             image_rect.top() + 12, "SESUDAH (EDIT)")

    @staticmethod
    def _draw_badge(painter: QPainter, x: float, y: float, text: str):
        text_width = painter.fontMetrics().horizontalAdvance(text)
        badge = QRectF(x, y, text_width + 20, 28)
        painter.setPen(QPen(QColor("#38BDF8"), 1))
        painter.setBrush(QColor(4, 8, 15, 225))
        painter.drawRoundedRect(badge, 10, 10)
        painter.setPen(QColor("#F2FAFF"))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)

    def mousePressEvent(self, event):
        if self.comparison_enabled and event.button() == Qt.MouseButton.LeftButton:
            self._move_split(event.position().x())

    def mouseMoveEvent(self, event):
        if self.comparison_enabled and event.buttons() & Qt.MouseButton.LeftButton:
            self._move_split(event.position().x())

    def _move_split(self, x: float):
        rect = self._display_rect
        if rect.isNull():
            return
        value = round(max(0, min(100, (x - rect.left()) / max(1, rect.width()) * 100)))
        self.split = value
        self.splitChanged.emit(value)
        self.update()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.filesDropped.emit(paths)
            event.acceptProposedAction()
        else:
            event.ignore()


class FilmstripPanel(HoverCard):
    filesDropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.filesDropped.emit(paths)
            event.acceptProposedAction()
        else:
            event.ignore()


ImageCanvas = BeforeAfterCanvas


class StudioPage:
    def __init__(self, context: dict, parent=None):
        self.context = context
        self.widget, self.layout = page_header(
            "Darkroom Studio", "Atur cahaya, warna, dan detail foto secara non-destruktif."
        )
        self.layout.setContentsMargins(18, 14, 18, 14)
        body = QHBoxLayout()
        body.setSpacing(12)

        left = FilmstripPanel()
        self.filmstrip_panel = left
        left.setMinimumWidth(270)
        left.setMaximumWidth(300)
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("ANTREAN FOTO"))
        file_buttons = QHBoxLayout()
        open_button = QPushButton("+ Pilih Foto")
        open_button.setObjectName("filmstripActionButton")
        open_button.clicked.connect(self._open)
        folder_button = QPushButton("📂 Buka Folder")
        folder_button.setObjectName("filmstripActionButton")
        folder_button.clicked.connect(self._choose_folder)
        file_buttons.addWidget(open_button, 1)
        file_buttons.addWidget(folder_button, 1)
        left_layout.addLayout(file_buttons)
        self.drop_hint = QLabel("Jatuhkan foto atau folder dari Explorer")
        self.drop_hint.setWordWrap(True)
        self.drop_hint.setStyleSheet("color:#8FA2BC;font-size:11px;")
        left_layout.addWidget(self.drop_hint)
        self.queue_scroll = QScrollArea()
        self.queue_scroll.setWidgetResizable(True)
        self.queue_content = QWidget()
        self.queue_layout = QVBoxLayout(self.queue_content)
        self.queue_scroll.setWidget(self.queue_content)
        left_layout.addWidget(self.queue_scroll, 2)
        left_layout.addWidget(QLabel("FILTER AI"))
        filters_scroll = QScrollArea()
        filters_scroll.setWidgetResizable(True)
        filters_content = QWidget()
        filters_layout = QVBoxLayout(filters_content)
        for name in FILTERS:
            button = QPushButton(f"✧  {name}")
            button.setObjectName("compactButton")
            button.clicked.connect(
                lambda checked=False, selected=name: self._apply_filter(selected)
            )
            filters_layout.addWidget(button)
        filters_scroll.setWidget(filters_content)
        left_layout.addWidget(filters_scroll, 3)
        body.addWidget(left)

        center = QVBoxLayout()
        zoom_row = QHBoxLayout()
        self.fit_button = QPushButton("Sesuaikan")
        self.actual_button = QPushButton("100%")
        self.fit_button.setObjectName("compactButton")
        self.actual_button.setObjectName("compactButton")
        self.fit_button.clicked.connect(lambda: self._set_zoom(True))
        self.actual_button.clicked.connect(lambda: self._set_zoom(False))
        self.undo_button = QPushButton("↩ Undo")
        self.redo_button = QPushButton("↪ Redo")
        self.export_button = QPushButton("Export")
        self.undo_button.setObjectName("compactButton")
        self.redo_button.setObjectName("compactButton")
        self.export_button.setObjectName("primaryButton")
        self.undo_button.clicked.connect(self._undo)
        self.redo_button.clicked.connect(self._redo)
        self.export_button.clicked.connect(self._export)
        self.compare_toggle = QPushButton("Before / After")
        self.compare_toggle.setObjectName("compactButton")
        self.compare_toggle.setCheckable(True)
        self.compare_toggle.setChecked(True)
        zoom_row.addWidget(self.fit_button)
        zoom_row.addWidget(self.actual_button)
        zoom_row.addWidget(self.undo_button)
        zoom_row.addWidget(self.redo_button)
        zoom_row.addWidget(self.compare_toggle)
        zoom_row.addWidget(self.export_button)
        zoom_row.addStretch(1)
        center.addLayout(zoom_row)
        crop_row = QHBoxLayout()
        crop_1_1 = QPushButton("Potong 1:1")
        crop_4_5 = QPushButton("Potong 4:5")
        crop_16_9 = QPushButton("Potong 16:9")
        crop_1_1.clicked.connect(lambda: self._crop_ratio(1, 1))
        crop_4_5.clicked.connect(lambda: self._crop_ratio(4, 5))
        crop_16_9.clicked.connect(lambda: self._crop_ratio(16, 9))
        for button in (crop_1_1, crop_4_5, crop_16_9):
            button.setObjectName("compactButton")
            crop_row.addWidget(button)
        crop_row.addStretch(1)
        center.addLayout(crop_row)
        transform_row = QHBoxLayout()
        rotate_left = QPushButton("Putar Kiri")
        rotate_right = QPushButton("Putar Kanan")
        flip = QPushButton("Balik")
        reset = QPushButton("Reset")
        for button in (rotate_left, rotate_right, flip, reset):
            button.setObjectName("compactButton")
        rotate_left.clicked.connect(lambda: self._transform("rotate-left"))
        rotate_right.clicked.connect(lambda: self._transform("rotate-right"))
        flip.clicked.connect(lambda: self._transform("flip"))
        reset.clicked.connect(self._reset)
        for button in (rotate_left, rotate_right, flip, reset):
            transform_row.addWidget(button)
        self.transform_buttons = [crop_1_1, crop_4_5, crop_16_9,
                                  rotate_left, rotate_right, flip]
        center.addLayout(transform_row)
        split_hint = QLabel("SEBELUM / SESUDAH   ·   Geser garis biru pada foto")
        split_hint.setStyleSheet("color:#91A2BA;font-size:11px;font-weight:600;")
        center.addWidget(split_hint)
        self.canvas = BeforeAfterCanvas()
        self.compare_toggle.toggled.connect(self.canvas.set_comparison_enabled)
        self.canvas.filesDropped.connect(self._drop_paths)
        center.addWidget(self.canvas, 1)
        self.split_slider = QSlider(Qt.Orientation.Horizontal)
        self.split_slider.setRange(0, 100)
        self.split_slider.setValue(50)
        self.split_slider.valueChanged.connect(self.canvas.set_split)
        self.canvas.splitChanged.connect(self.split_slider.setValue)
        center.addWidget(self.split_slider)
        self.edit_status = QLabel("Buka foto untuk mulai mengedit.")
        self.edit_status.setStyleSheet("color:#91A2BA;font-size:11px;")
        center.addWidget(self.edit_status)
        self.layout.addLayout(body, 1)
        body.addLayout(center, 1)

        right = HoverCard()
        right.setMinimumWidth(340)
        right.setMaximumWidth(390)
        right_layout = QVBoxLayout(right)
        right_layout.addWidget(QLabel("HISTOGRAM RGB"))
        self.histogram = HistogramWidget()
        right_layout.addWidget(self.histogram)
        self.control_tabs = QTabWidget()
        self.sliders: dict[str, QSlider] = {}
        self.slider_labels: dict[str, QLabel] = {}
        self._batch_setting_sliders = False
        self._slider_dragging = False
        for tab_name, slider_names in CONTROL_GROUPS.items():
            tab = QWidget()
            form = QFormLayout(tab)
            form.setContentsMargins(10, 12, 10, 12)
            for name in slider_names:
                minimum, maximum = SLIDERS[name]
                label = QLabel("0")
                slider = QSlider(Qt.Orientation.Horizontal)
                slider.setRange(minimum, maximum)
                slider.sliderPressed.connect(self._begin_slider_edit)
                slider.sliderReleased.connect(self._finish_slider_edit)
                slider.valueChanged.connect(
                    lambda value, n=name, l=label: self._slider_changed(n, value, l)
                )
                field = QWidget()
                field_layout = QHBoxLayout(field)
                field_layout.setContentsMargins(0, 0, 0, 0)
                field_layout.addWidget(slider, 1)
                field_layout.addWidget(label)
                form.addRow(SLIDER_LABELS.get(name, name), field)
                self.sliders[name] = slider
                self.slider_labels[name] = label
            self.control_tabs.addTab(tab, tab_name)
        ai_tab = QWidget()
        ai_layout = QVBoxLayout(ai_tab)
        self.ai_buttons: list[QPushButton] = []
        for title, action in (
            ("✨ AI Atur Nada Otomatis", self._auto_tone),
            ("☀ AI Terangi Foto", self._ai_relight),
            ("🌤️ AI Redam Cahaya Berlebih", self._ai_recover_highlights),
            ("✦ AI Haluskan Detail", self._ai_smooth),
        ):
            button = QPushButton(title)
            button.setObjectName("aiActionButton")
            button.clicked.connect(action)
            ai_layout.addWidget(button)
            self.ai_buttons.append(button)
        self.ai_progress = QProgressBar()
        self.ai_progress.setObjectName("aiProgress")
        self.ai_progress.setRange(0, 100)
        self.ai_progress.setValue(0)
        self.ai_progress.setFormat("%p%")
        self.ai_progress.setVisible(False)
        self.ai_status = QLabel("Siap memproses foto.")
        self.ai_status.setWordWrap(True)
        self.ai_status.setVisible(False)
        ai_layout.addWidget(self.ai_progress)
        ai_layout.addWidget(self.ai_status)
        ai_layout.addStretch(1)
        self.control_tabs.addTab(ai_tab, "Filter AI")
        self.control_tabs.setObjectName("compactTabs")
        self.control_tabs.setMinimumWidth(340)
        self.control_tabs.tabBar().setUsesScrollButtons(False)
        right_layout.addWidget(self.control_tabs, 1)
        body.addWidget(right)
        left.filesDropped.connect(self._drop_paths)
        self.full_image: np.ndarray | None = None
        self.preview_image: np.ndarray | None = None
        self._preview_output: np.ndarray | None = None
        self._base_pipeline: list[tuple[str, tuple[int, int] | None]] = []
        self._active_preset: FilterPreset | None = None
        self._adjustments: dict[str, float] = {}
        self._ai_busy = False
        self._preview_version = 0
        self._preview_busy = False
        self._preview_pending = False
        self._preview_timer = QTimer(self.widget)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(30)
        self._preview_timer.timeout.connect(self._start_preview_render)
        self._transform_busy = False
        self.current_path: Path | None = None
        self._restore_slider_values: dict[str, int] | None = None
        self._queue_paths: list[Path] = []
        self._thumbnail_labels: list[QLabel] = []
        self.undo_stack: list[EditState] = []
        self.redo_stack: list[EditState] = []
        self._undo_limit = 20
        self.undo_shortcut = QShortcut(QKeySequence("Ctrl+Z"), self.widget)
        self.redo_shortcut = QShortcut(QKeySequence("Ctrl+Y"), self.widget)
        self.undo_shortcut.activated.connect(self._undo)
        self.redo_shortcut.activated.connect(self._redo)
        self._update_history_buttons()

    def _workspace(self) -> Path:
        workspace = self.context.get("studio_workspace") or self.context.get("workspace")
        if not workspace:
            raise ValueError("Pilih folder kerja terlebih dahulu.")
        return Path(workspace)

    def _remember_workspace(self, folder: Path):
        root = Path(folder).expanduser().resolve(strict=True)
        self.context["workspace"] = root
        self.context["studio_workspace"] = root
        remember_workspace = self.context.get("remember_workspace")
        if remember_workspace:
            remember_workspace(root, "studio")

    def activate(self):
        workspace = self.context.get("studio_workspace")
        if workspace and Path(workspace).is_dir():
            self.context["workspace"] = Path(workspace)

    def restore_session(self, folder: Path | None = None):
        database = self.context.get("database")
        if not database:
            return
        root = folder
        if root is None:
            saved_folder = database.get_setting("studio_workspace_folder")
            root = Path(saved_folder).expanduser() if saved_folder else None
        if root and root.is_dir():
            root = root.resolve(strict=True)
            self.context["studio_workspace"] = root
            self.context["workspace"] = root

        saved_photo = database.get_setting("studio_last_photo")
        if not saved_photo:
            return
        photo = Path(saved_photo).expanduser()
        if root is None:
            if not photo.is_file():
                self.edit_status.setText(f"Foto sesi sebelumnya tidak ditemukan: {photo}")
                return
            root = photo.parent.resolve(strict=True)
        try:
            safe_photo = SecurityGuard.validate_path(photo, root)
            if not SecurityGuard.is_safe_path(safe_photo, root) or not safe_photo.is_file():
                raise FileNotFoundError(safe_photo)
        except (OSError, ValueError, PermissionError) as exc:
            self.edit_status.setText(f"Foto sesi sebelumnya tidak dapat dipulihkan: {exc}")
            return
        self.context["studio_workspace"] = root
        self.context["workspace"] = root
        self._restore_slider_values = self._read_saved_slider_values(database)
        self._load(safe_photo)

    @staticmethod
    def _read_saved_slider_values(database) -> dict[str, int]:
        stored = database.get_setting("studio_sliders_json", "{}")
        try:
            values = json.loads(stored or "{}")
        except json.JSONDecodeError:
            return {}
        if not isinstance(values, dict):
            return {}
        restored = {}
        for name, value in values.items():
            try:
                restored[name] = int(round(float(value)))
            except (TypeError, ValueError, OverflowError):
                continue
        return restored

    def save_session_state(self):
        database = self.context.get("database")
        if not database:
            return
        settings = {
            "studio_sliders_json": json.dumps(
                {name: slider.value() for name, slider in self.sliders.items()}
            )
        }
        workspace = self.context.get("studio_workspace")
        if workspace:
            settings["studio_workspace_folder"] = str(workspace)
        if self.current_path:
            settings["studio_last_photo"] = str(self.current_path)
        database.set_settings(settings)

    def _open(self):
        start = str(self.context.get("workspace") or Path.home())
        paths, _ = QFileDialog.getOpenFileNames(
            self.widget, "Pilih satu atau beberapa foto", start,
            "Foto (*.jpg *.jpeg *.png *.webp *.heic *.heif)",
        )
        if not paths:
            return
        first = Path(paths[0]).resolve(strict=True)
        workspace = first.parent
        self._remember_workspace(workspace)
        accepted = []
        for path in paths:
            safe_path = SecurityGuard.validate_path(path, workspace)
            if safe_path.is_file() and safe_path.suffix.lower() in IMAGE_SUFFIXES:
                accepted.append(safe_path)
        if accepted:
            self._load(accepted[0], queue_paths=accepted)
            self.drop_hint.setText(f"{len(accepted)} foto dimuat dalam antrean.")
        else:
            self.drop_hint.setText("Tidak ada foto yang dapat dibuka dari pilihan ini.")

    def _choose_folder(self):
        selected = QFileDialog.getExistingDirectory(
            self.widget, "Buka folder foto", str(self.context.get("workspace") or Path.home())
        )
        if selected:
            self._open_folder_path(Path(selected))

    def _open_folder_path(self, folder: Path):
        root = folder.expanduser().resolve(strict=True)
        if not root.is_dir():
            raise NotADirectoryError(root)
        self._remember_workspace(root)
        self.drop_hint.setText(f"Membaca foto dari {root}…")

        def find_images():
            found = []
            for candidate in root.rglob("*"):
                safe_path = SecurityGuard.validate_path(candidate, root)
                if safe_path.is_file() and safe_path.suffix.lower() in IMAGE_SUFFIXES:
                    found.append(safe_path)
            return sorted(found)

        start_worker(self.widget, find_images, on_result=self._folder_loaded)

    def _folder_loaded(self, paths: list[Path]):
        if not paths:
            self.drop_hint.setText("Folder ini belum berisi foto yang didukung.")
            return
        self._load(paths[0], queue_paths=paths)
        self.drop_hint.setText(f"{len(paths)} foto masuk ke antrean.")

    def _drop_paths(self, dropped: list[str]):
        paths = [Path(path).expanduser() for path in dropped if path]
        folders = [path for path in paths if path.is_dir()]
        if folders:
            self._open_folder_path(folders[0])
            return
        files = [path for path in paths if path.suffix.lower() in IMAGE_SUFFIXES]
        if not files:
            self.drop_hint.setText("Tarik foto atau satu folder yang berisi foto.")
            return
        workspace_value = self.context.get("workspace")
        try:
            if not workspace_value:
                raise ValueError("Folder kerja belum dipilih.")
            workspace = Path(workspace_value)
            safe_files = [SecurityGuard.validate_path(path, workspace) for path in files]
        except (ValueError, PermissionError, FileNotFoundError):
            workspace = files[0].resolve(strict=True).parent
            safe_files = [
                SecurityGuard.validate_path(path, workspace)
                for path in files if path.resolve(strict=True).parent == workspace
            ]
        if safe_files:
            self._remember_workspace(workspace)
            self._load(safe_files[0], queue_paths=safe_files)
            self.drop_hint.setText(f"{len(safe_files)} foto diterima dari Explorer.")
        else:
            self.drop_hint.setText("Pilih foto dari folder yang sama untuk antrean.")

    def load_selected(self, path: Path):
        selected = Path(path).expanduser().resolve(strict=True)
        workspace_value = self.context.get("studio_workspace")
        if not workspace_value or not SecurityGuard.is_safe_path(selected, workspace_value):
            self._remember_workspace(selected.parent)
        self._load(selected)

    def _load(self, path: Path, queue_paths: list[Path] | None = None):
        workspace = self._workspace()
        safe_path = SecurityGuard.validate_path(path, workspace)
        selected_queue = list(queue_paths) if queue_paths is not None else None

        def load_image():
            image = ImageProcessor(workspace).load(safe_path)
            queue = selected_queue
            if queue is None:
                queue = []
                for candidate in safe_path.parent.iterdir():
                    safe_candidate = SecurityGuard.validate_path(candidate, workspace)
                    if safe_candidate.is_file() and safe_candidate.suffix.lower() in IMAGE_SUFFIXES:
                        queue.append(safe_candidate)
            queue = sorted(SecurityGuard.validate_path(candidate, workspace) for candidate in queue)
            thumbs = []
            for candidate in queue:
                raw = SecurityGuard.read_image_bytes(candidate, workspace)
                thumb = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_REDUCED_COLOR_8)
                if thumb is not None:
                    thumbs.append((candidate, image_to_qimage(thumb)))
            return safe_path, image, thumbs
        start_worker(self.widget, load_image, on_result=self._loaded)

    def _loaded(self, result):
        path, image, thumbs = result
        self._preview_version += 1
        self.current_path = path
        self.full_image = image
        self.preview_image = ImageProcessor.make_preview(image, 1280)
        self._preview_output = self.preview_image
        self._base_pipeline.clear()
        self._active_preset = None
        self._adjustments.clear()
        self.undo_stack.clear()
        self.redo_stack.clear()
        for name, slider in self.sliders.items():
            slider.blockSignals(True)
            slider.setValue(0)
            slider.blockSignals(False)
            self.slider_labels[name].setText("0")
        if self._restore_slider_values is not None:
            self._batch_setting_sliders = True
            try:
                for name, value in self._restore_slider_values.items():
                    slider = self.sliders.get(name)
                    if slider is None:
                        continue
                    slider.blockSignals(True)
                    slider.setValue(value)
                    slider.blockSignals(False)
                    self._adjustments[name] = slider.value()
                    self.slider_labels[name].setText(str(slider.value()))
            finally:
                self._batch_setting_sliders = False
            self._restore_slider_values = None
        self._render()
        self._render_histogram(self.preview_image)
        self._render_queue(thumbs)
        if self._adjustments:
            self._queue_adjustments()
        self._update_history_buttons()
        self.edit_status.setText(
            f"Pratinjau proxy {self.preview_image.shape[1]} × {self.preview_image.shape[0]} px"
        )

    def _render_queue(self, thumbs):
        while self.queue_layout.count():
            item = self.queue_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._thumbnail_labels.clear()
        self._queue_paths = [path for path, _ in thumbs]
        for path, thumb in thumbs:
            tile = HoverCard()
            tile_layout = QVBoxLayout(tile)
            tile_layout.setContentsMargins(8, 8, 8, 8)
            preview = QLabel()
            preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
            preview.setPixmap(QPixmap.fromImage(thumb).scaled(
                190, 96, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ))
            self._thumbnail_labels.append(preview)
            tile_layout.addWidget(preview)
            name = QLabel(path.name)
            name.setWordWrap(True)
            name.setToolTip(str(path))
            tile_layout.addWidget(name)
            open_image = QPushButton("Buka Foto")
            open_image.setObjectName("compactButton")
            open_image.clicked.connect(
                lambda checked=False, selected=path: self._load(selected)
            )
            tile_layout.addWidget(open_image)
            self.queue_layout.addWidget(tile)
        self.queue_layout.addStretch(1)

    def clear_memory_cache(self) -> int:
        thumbnail_count = len(self._thumbnail_labels)
        history_count = len(self.undo_stack) + len(self.redo_stack)
        for label in self._thumbnail_labels:
            label.setText("Thumbnail dikosongkan")
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.canvas.set_images(QPixmap(), QPixmap())
        self._update_history_buttons()
        if self.preview_image is not None:
            self.edit_status.setText(
                "Cache visual dibersihkan; gambar kerja tersimpan dan akan tampil kembali saat dibuka."
            )
        return thumbnail_count + history_count + 2

    def refresh_preview(self):
        if self.preview_image is not None:
            self._render()
            image = self._preview_output if self._preview_output is not None else self.preview_image
            self._render_histogram(image)

    def _slider_changed(self, name, value, label):
        if not self._batch_setting_sliders and not self._slider_dragging:
            self._push_undo()
        label.setText(str(value))
        self._adjustments[name] = value
        self._queue_adjustments()

    def _begin_slider_edit(self):
        if not self._slider_dragging:
            self._push_undo()
            self._slider_dragging = True

    def _finish_slider_edit(self):
        self._slider_dragging = False

    def _queue_adjustments(self):
        if self.preview_image is None:
            return
        self._preview_version += 1
        self._preview_pending = True
        self._preview_timer.start()

    def _start_preview_render(self):
        if self.preview_image is None:
            return
        if self._preview_busy:
            self._preview_pending = True
            return
        self._preview_pending = False
        self._preview_busy = True
        version = self._preview_version
        base = self.preview_image
        preset = deepcopy(self._active_preset)
        adjustments = dict(self._adjustments)

        def render():
            image = ImageProcessor.apply_preset(base, preset)
            return version, ImageProcessor.apply_preview(image, adjustments)

        start_worker(
            self.widget, render,
            on_result=self._set_preview,
            on_finished=self._preview_finished,
        )

    def _set_preview(self, result):
        version, image = result
        if version != self._preview_version:
            return
        self._preview_output = image
        self._render()
        self._render_histogram(image)

    def _preview_finished(self):
        self._preview_busy = False
        if self._preview_pending:
            self._preview_pending = False
            self._preview_timer.start(0)

    def _render(self):
        if self.preview_image is None:
            return
        before = QPixmap.fromImage(image_to_qimage(self.preview_image))
        after = QPixmap.fromImage(image_to_qimage(
            self._preview_output if self._preview_output is not None else self.preview_image
        ))
        self.canvas.set_images(before, after)

    def _render_histogram(self, image):
        sample = image[::4, ::4]
        self.histogram.set_histograms(
            [cv2.calcHist([sample], [channel], None, [64], [0, 256]).flatten()
             for channel in (2, 1, 0)]
        )

    def _capture_state(self) -> EditState:
        if self.preview_image is None:
            raise RuntimeError("Tidak ada gambar yang dapat disimpan ke riwayat edit.")
        return {
            "preview_image": self.preview_image,
            "pipeline": list(self._base_pipeline),
            "preset": deepcopy(self._active_preset),
            "adjustments": dict(self._adjustments),
        }

    def _push_undo(self):
        if self.preview_image is None:
            return
        self.undo_stack.append(self._capture_state())
        if len(self.undo_stack) > self._undo_limit:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        self._update_history_buttons()

    def _restore_state(self, state: EditState):
        self.preview_image = state["preview_image"]
        self._base_pipeline = list(state["pipeline"])
        self._active_preset = deepcopy(state["preset"])
        self._adjustments = dict(state["adjustments"])
        self._batch_setting_sliders = True
        try:
            for name, slider in self.sliders.items():
                value = round(self._adjustments.get(name, 0))
                slider.blockSignals(True)
                slider.setValue(value)
                slider.blockSignals(False)
                self.slider_labels[name].setText(str(value))
        finally:
            self._batch_setting_sliders = False
        self._preview_output = self.preview_image
        self._render()
        self._queue_adjustments()
        self._update_history_buttons()

    def _undo(self):
        if not self.undo_stack:
            return
        self.redo_stack.append(self._capture_state())
        state = self.undo_stack.pop()
        self._restore_state(state)

    def _redo(self):
        if not self.redo_stack:
            return
        self.undo_stack.append(self._capture_state())
        if len(self.undo_stack) > self._undo_limit:
            self.undo_stack.pop(0)
        state = self.redo_stack.pop()
        self._restore_state(state)

    def _update_history_buttons(self):
        self.undo_button.setEnabled(bool(self.undo_stack))
        self.redo_button.setEnabled(bool(self.redo_stack))

    def _export(self):
        if self.full_image is None or self.current_path is None:
            self.edit_status.setText("Pilih foto sebelum mengekspor.")
            return
        workspace = self._workspace()
        suggested = self.current_path.parent / f"{self.current_path.stem}_edited.jpg"
        destination_text, selected_filter = QFileDialog.getSaveFileName(
            self.widget, "Ekspor hasil edit", str(suggested),
            "JPEG Image (*.jpg *.jpeg);;PNG Image (*.png);;WebP Image (*.webp)",
        )
        if not destination_text:
            return
        destination = Path(destination_text)
        if not destination.suffix:
            extension = ".png" if "PNG" in selected_filter else (
                ".webp" if "WebP" in selected_filter else ".jpg"
            )
            destination = destination.with_suffix(extension)
        if destination.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
            self.edit_status.setText("Format ekspor harus JPG, PNG, atau WebP.")
            return
        try:
            destination = destination.expanduser().resolve(strict=False)
            system_directories = [
                Path(os.environ.get("WINDIR", r"C:\Windows")),
                Path(r"C:\Program Files"),
            ]
            program_files = os.environ.get("ProgramFiles")
            if program_files:
                system_directories.append(Path(program_files))
            program_files_x86 = os.environ.get("ProgramFiles(x86)")
            if program_files_x86:
                system_directories.append(Path(program_files_x86))
            destination_key = os.path.normcase(os.path.abspath(str(destination)))
            for system_directory in system_directories:
                system_key = os.path.normcase(
                    os.path.abspath(str(system_directory.resolve(strict=False)))
                )
                try:
                    common_path = os.path.commonpath((destination_key, system_key))
                except ValueError:
                    continue
                if common_path == system_key:
                    raise PermissionError(
                        f"Folder sistem Windows tidak dapat digunakan untuk ekspor: "
                        f"{system_directory}"
                    )
            if destination.is_dir():
                raise IsADirectoryError(destination)
            if not destination.parent.is_dir():
                raise FileNotFoundError(
                    f"Folder tujuan tidak ditemukan: {destination.parent}"
                )
        except (OSError, ValueError) as exc:
            self.edit_status.setText(f"Lokasi ekspor tidak valid: {exc}")
            return
        full_image = self.full_image
        pipeline = list(self._base_pipeline)
        preset = deepcopy(self._active_preset)
        adjustments = dict(self._adjustments)
        self.export_button.setEnabled(False)
        self.edit_status.setText("Memproses resolusi penuh untuk ekspor…")

        def render_and_export():
            image = full_image
            enhancer = AIEnhancer(workspace)
            for operation, argument in pipeline:
                if operation.startswith("ai:"):
                    mode = operation.partition(":")[2]
                    if mode == "tone":
                        image = enhancer.auto_rescue_image(image)
                    elif mode == "relight":
                        image = ImageProcessor.apply(
                            image, {"Exposure": 0.35, "Shadows": 24, "Highlights": -10}
                        )
                    elif mode == "highlight_recovery":
                        image = recover_highlights_selective(image)
                    else:
                        image = cv2.bilateralFilter(
                            image, d=9, sigmaColor=48, sigmaSpace=48
                        )
                else:
                    image = ImageProcessor.apply_transform(image, operation, argument)
            image = ImageProcessor.apply_preset(image, preset)
            image = ImageProcessor.apply(image, adjustments)
            return ImageProcessor(workspace).export(
                image, destination, allow_external_destination=True
            )

        start_worker(
            self.widget, render_and_export,
            on_result=self._export_completed,
            on_finished=lambda: self.export_button.setEnabled(True),
        )

    def _export_completed(self, path: Path):
        self.edit_status.setText(f"Ekspor selesai · {path}")
        message = QMessageBox(self.widget)
        message.setIcon(QMessageBox.Icon.Information)
        message.setWindowTitle("Ekspor selesai")
        message.setText(f"File berhasil disimpan:\n{path}")
        open_button = message.addButton(
            "📂 Buka Lokasi File", QMessageBox.ButtonRole.ActionRole
        )
        message.addButton(QMessageBox.StandardButton.Ok)
        message.exec()
        if message.clickedButton() is open_button:
            try:
                subprocess.Popen(
                    ["explorer", f"/select,{os.path.normpath(str(path))}"]
                )
            except OSError as exc:
                QMessageBox.warning(
                    self.widget, "Tidak dapat membuka lokasi",
                    f"File tersimpan, tetapi Explorer gagal dibuka: {exc}",
                )

    def _set_zoom(self, fit: bool):
        self.canvas.fit = fit
        self.canvas.zoom = 1.0
        self.canvas.update()

    def _apply_filter(self, name: str):
        if name not in FILTERS or self.preview_image is None:
            return
        self._push_undo()
        self._active_preset = deepcopy(FILTERS[name])
        values = self._active_preset["sliders"]
        self._batch_setting_sliders = True
        try:
            for slider_name, slider in self.sliders.items():
                value = round(values.get(slider_name, 0))
                slider.blockSignals(True)
                slider.setValue(value)
                slider.blockSignals(False)
                self._adjustments[slider_name] = value
                self.slider_labels[slider_name].setText(str(value))
        finally:
            self._batch_setting_sliders = False
        self.edit_status.setText(f"Preset aktif · {name}")
        self._queue_adjustments()

    def _crop_ratio(self, ratio_width: int, ratio_height: int):
        self._run_transform("crop", (ratio_width, ratio_height))

    def _transform(self, operation: str):
        self._run_transform(operation)

    def _run_transform(self, operation: str, ratio: tuple[int, int] | None = None):
        if self.preview_image is None or self._transform_busy:
            return
        image = self.preview_image
        for button in self.transform_buttons:
            button.setEnabled(False)
        self._transform_busy = True

        def transform():
            return ImageProcessor.apply_transform(image, operation, ratio)

        start_worker(
            self.widget, transform,
            on_result=lambda output: self._set_transformed(output, image, operation, ratio),
            on_finished=self._transform_finished,
        )

    def _set_transformed(self, image, previous_image, operation, ratio):
        if self.preview_image is not previous_image:
            return
        self._push_undo()
        self.preview_image = image
        self._base_pipeline.append((operation, ratio))
        self._preview_output = image
        self._queue_adjustments()

    def _transform_finished(self):
        self._transform_busy = False
        for button in self.transform_buttons:
            button.setEnabled(True)

    def _reset(self):
        if self.full_image is None:
            return
        self._push_undo()
        self.preview_image = ImageProcessor.make_preview(self.full_image, 1280)
        self._preview_output = self.preview_image
        self._base_pipeline.clear()
        self._active_preset = None
        self._adjustments.clear()
        for name, slider in self.sliders.items():
            slider.blockSignals(True)
            slider.setValue(0)
            slider.blockSignals(False)
            self.slider_labels[name].setText("0")
        self._queue_adjustments()

    def _ai_operation(self, operation: str):
        if self.preview_image is None or self._ai_busy:
            return
        image = self.preview_image
        workspace = self._workspace()
        self._ai_busy = True
        for button in self.ai_buttons:
            button.setEnabled(False)
        self.ai_progress.setValue(0)
        self.ai_progress.setVisible(True)
        self.ai_status.setText("Menyiapkan proses AI... 0%")
        self.ai_status.setVisible(True)

        def enhance(progress=None):
            if progress:
                progress.emit(5, "Menganalisis pencahayaan...")
            mean_luminance = float(np.mean(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)))
            if progress:
                progress.emit(35, f"Menganalisis pencahayaan ({mean_luminance:.0f}/255)...")
            if operation == "tone":
                if progress:
                    progress.emit(80, "Menerapkan koreksi AI...")
                result = AIEnhancer(workspace).auto_rescue_image(image, use_model=False)
            elif operation == "relight":
                if progress:
                    progress.emit(80, "Menerapkan koreksi AI...")
                result = ImageProcessor.apply_preview(
                    image, {"Exposure": 0.35, "Shadows": 24, "Highlights": -10}
                )
            elif operation == "highlight_recovery":
                if progress:
                    progress.emit(65, "Memulihkan detail cahaya berlebih...")
                result = recover_highlights_selective(image)
            else:
                if progress:
                    progress.emit(80, "Menerapkan koreksi AI...")
                result = cv2.bilateralFilter(image, d=9, sigmaColor=48, sigmaSpace=48)
            if progress:
                progress.emit(100, "Selesai")
            return result

        start_worker(
            self.widget, enhance,
            on_result=lambda result: self._ai_completed(result, image, operation),
            on_progress=self._ai_progress_update,
            on_finished=self._ai_finished,
            pass_progress=True,
        )

    def _ai_progress_update(self, value: int, stage: str):
        self.ai_progress.setValue(value)
        self.ai_status.setText(f"{stage} {value}%")

    def _ai_completed(self, result, previous_image, operation: str):
        if self.preview_image is not previous_image:
            self.edit_status.setText("Hasil AI diabaikan karena gambar dasar telah berubah.")
            return
        self._push_undo()
        self.preview_image = result
        self._base_pipeline.append((f"ai:{operation}", None))
        self._preview_output = result
        self._queue_adjustments()
        self.edit_status.setText("Hasil AI diterapkan pada pratinjau proxy.")

    def _ai_finished(self):
        self._ai_busy = False
        for button in self.ai_buttons:
            button.setEnabled(True)

    def _auto_tone(self):
        self._ai_operation("tone")

    def _ai_relight(self):
        self._ai_operation("relight")

    def _ai_recover_highlights(self):
        self._ai_operation("highlight_recovery")

    def _ai_smooth(self):
        self._ai_operation("smooth")
