"""Batch watermark/export controls with an offline live-preview canvas."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess

import cv2
import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QColorDialog, QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSlider, QSpinBox,
    QVBoxLayout, QWidget,
)

from core.image_processor import ImageProcessor
from core.security_guard import SecurityGuard
from .common import image_to_qimage, page_header, start_worker

POSITIONS = [
    ("Kiri atas", "left-top"), ("Tengah atas", "center-top"), ("Kanan atas", "right-top"),
    ("Kiri tengah", "left-middle"), ("Tengah", "center-middle"), ("Kanan tengah", "right-middle"),
    ("Kiri bawah", "left-bottom"), ("Tengah bawah", "center-bottom"), ("Kanan bawah", "right-bottom"),
]


class ExportPage:
    def __init__(self, context: dict, parent=None):
        self.context = context
        self.widget, self.layout = page_header(
            "Export & Watermark", "Tambahkan watermark dan ekspor kumpulan foto secara lokal."
        )
        self.layout.setContentsMargins(22, 18, 22, 18)
        columns = QHBoxLayout()
        columns.setSpacing(18)
        controls_widget = QWidget()
        form = QFormLayout(controls_widget)
        form.setVerticalSpacing(12)
        self.source = None
        self.files: list[Path] = []
        self.logo_path: Path | None = None
        self.preview_path: Path | None = None

        self.source_label = QLabel("Folder sumber belum dipilih")
        choose = QPushButton("Pilih Folder Foto")
        choose.clicked.connect(self._choose)
        source_row = QHBoxLayout()
        source_row.addWidget(self.source_label, 1)
        source_row.addWidget(choose)
        form.addRow("Folder sumber", source_row)

        self.watermark = QLineEdit()
        self.watermark.setPlaceholderText("Teks watermark atau nama studio")
        self.watermark.textChanged.connect(self._queue_preview)
        form.addRow("Watermark teks", self.watermark)
        self.font = QComboBox()
        self.font.addItems(["Arial", "Segoe UI", "Times New Roman"])
        self.font.currentIndexChanged.connect(self._queue_preview)
        form.addRow("Jenis huruf", self.font)
        self.color = QColor(238, 248, 255)
        self.color_button = QPushButton("◉  Pilih Warna")
        self.color_button.setStyleSheet("color:#EEF8FF;background:#26344A;")
        self.color_button.clicked.connect(self._choose_color)
        form.addRow("Warna teks", self.color_button)
        self.position = QComboBox()
        for label, value in POSITIONS:
            self.position.addItem(label, value)
        self.position.setCurrentIndex(8)
        self.position.currentIndexChanged.connect(self._queue_preview)
        form.addRow("Posisi 9 titik", self.position)
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(78)
        self.opacity.valueChanged.connect(self._queue_preview)
        form.addRow("Opasitas", self.opacity)
        self.rotation = QSpinBox()
        self.rotation.setRange(-180, 180)
        self.rotation.valueChanged.connect(self._queue_preview)
        form.addRow("Rotasi", self.rotation)

        self.logo_label = QLabel("Logo belum dipilih")
        logo_button = QPushButton("Pilih Logo PNG")
        logo_button.clicked.connect(self._choose_logo)
        logo_row = QHBoxLayout()
        logo_row.addWidget(self.logo_label, 1)
        logo_row.addWidget(logo_button)
        form.addRow("Watermark logo", logo_row)

        self.width = QSpinBox()
        self.width.setRange(0, 30000)
        self.width.setSpecialValueText("Original width")
        self.width.valueChanged.connect(self._queue_preview)
        form.addRow("Lebar (px)", self.width)
        self.height = QSpinBox()
        self.height.setRange(0, 30000)
        self.height.setSpecialValueText("Keep aspect ratio")
        self.height.valueChanged.connect(self._queue_preview)
        form.addRow("Tinggi (px)", self.height)
        self.format = QComboBox()
        self.format.addItems(["JPG", "PNG", "WebP"])
        self.format.currentIndexChanged.connect(self._queue_preview)
        form.addRow("Format keluaran", self.format)
        self.quality = QSpinBox()
        self.quality.setRange(20, 100)
        self.quality.setValue(88)
        self.quality.valueChanged.connect(self._queue_preview)
        form.addRow("Kualitas kompresi", self.quality)
        self.strip_metadata = QCheckBox("Hapus metadata EXIF/lokasi demi privasi")
        self.strip_metadata.setChecked(True)
        form.addRow("Privacy", self.strip_metadata)

        self.run_button = QPushButton("✦  Export & Watermark")
        self.run_button.setObjectName("primaryButton")
        self.run_button.clicked.connect(self._export)
        form.addRow("", self.run_button)
        self.status = QLabel("Metadata dihapus secara default saat ekspor.")
        form.addRow("", self.status)
        controls_scroll = QScrollArea()
        controls_scroll.setWidgetResizable(True)
        controls_scroll.setWidget(controls_widget)
        columns.addWidget(controls_scroll, 3)

        preview_card = QWidget()
        preview_card.setObjectName("glassCard")
        preview_layout = QVBoxLayout(preview_card)
        preview_layout.addWidget(QLabel("PRATINJAU EKSPOR"))
        preview_layout.addWidget(QLabel("Contoh foto diperbarui saat pengaturan berubah."))
        self.preview = QLabel("Pilih folder sumber untuk melihat pratinjau")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(420, 400)
        self.preview.setStyleSheet("background:#070B13;border:1px solid #263952;border-radius:12px;")
        preview_layout.addWidget(self.preview, 1)
        self.preview_status = QLabel("Pratinjau diproses secara lokal.")
        preview_layout.addWidget(self.preview_status)
        columns.addWidget(preview_card, 2)
        self.layout.addLayout(columns, 1)
        self._preview_timer = QTimer(self.widget)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(180)
        self._preview_timer.timeout.connect(self._render_preview)

    def _choose(self):
        folder = QFileDialog.getExistingDirectory(self.widget, "Pilih folder foto", str(Path.home()))
        if not folder:
            return
        self._set_source_folder(Path(folder), remember=True)

    def restore_folder(self, folder: Path):
        try:
            self._set_source_folder(folder, remember=False)
        except (OSError, ValueError, PermissionError) as exc:
            self.status.setText(f"Folder sesi sebelumnya tidak dapat dipulihkan: {exc}")

    def _set_source_folder(self, folder: Path, remember: bool):
        source = SecurityGuard.validate_path(folder, folder)
        if not source.is_dir():
            raise NotADirectoryError(source)
        self.source = source
        self.context["workspace"] = self.source
        if remember:
            remember_workspace = self.context.get("remember_workspace")
            if remember_workspace:
                remember_workspace(self.source, "export")
        self.files = []
        for path in self.source.iterdir():
            safe_path = SecurityGuard.validate_path(path, self.source)
            if safe_path.is_file() and safe_path.suffix.lower() in {
                ".jpg", ".jpeg", ".png", ".webp", ".heic"
            }:
                self.files.append(safe_path)
        self.preview_path = self.files[0] if self.files else None
        self.source_label.setText(f"{self.source}  ·  {len(self.files)} foto")
        self._queue_preview()

    def _choose_color(self):
        color = QColorDialog.getColor(self.color, self.widget, "Warna watermark")
        if color.isValid():
            self.color = color
            self.color_button.setStyleSheet(
                f"color:{color.name()};background:#26344A;border:1px solid {color.name()};"
            )
            self._queue_preview()

    def _choose_logo(self):
        if not self.source:
            return
        path, _ = QFileDialog.getOpenFileName(
            self.widget, "Pilih logo", str(self.source), "Logo PNG (*.png);;Gambar (*.jpg *.jpeg *.webp)"
        )
        if path:
            self.logo_path = SecurityGuard.validate_path(path, self.source)
            self.logo_label.setText(self.logo_path.name)
            self._queue_preview()

    def _style(self) -> dict:
        font_files = {
            "Arial": "C:/Windows/Fonts/arial.ttf",
            "Segoe UI": "C:/Windows/Fonts/segoeui.ttf",
            "Times New Roman": "C:/Windows/Fonts/times.ttf",
        }
        return {
            "font": font_files[self.font.currentText()],
            "position": self.position.currentData(),
            "color": (self.color.red(), self.color.green(), self.color.blue()),
            "opacity": round(self.opacity.value() * 2.55),
            "rotation": self.rotation.value(),
            "scale": 0.035,
        }

    def _queue_preview(self, *args):
        if self.preview_path:
            self._preview_timer.start()

    def _render_preview(self):
        if not self.preview_path or not self.source:
            return
        source = self.preview_path
        workspace = self.source
        watermark = self.watermark.text().strip()
        style = self._style()
        logo_path = self.logo_path
        width, height = self.width.value(), self.height.value()

        def render():
            processor = ImageProcessor(workspace)
            image = processor.load(source)
            target_width, target_height = width, height
            if target_width and target_height:
                size = (target_width, target_height)
            elif target_width:
                size = (target_width, round(image.shape[0] * target_width / image.shape[1]))
            elif target_height:
                size = (round(image.shape[1] * target_height / image.shape[0]), target_height)
            else:
                size = None
            if size:
                image = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
            if watermark:
                image = ImageProcessor.apply_text_watermark(image, watermark, style)
            if logo_path:
                raw_logo = SecurityGuard.read_image_bytes(logo_path, workspace)
                logo = cv2.imdecode(np.frombuffer(raw_logo, np.uint8), cv2.IMREAD_UNCHANGED)
                if logo is None:
                    raise ValueError(f"Logo tidak dapat dibaca: {logo_path.name}")
                if logo.ndim == 2:
                    logo = cv2.cvtColor(logo, cv2.COLOR_GRAY2BGR)
                logo_width = max(1, min(image.shape[1] // 5, logo.shape[1]))
                logo_height = max(1, round(logo.shape[0] * logo_width / logo.shape[1]))
                logo = cv2.resize(logo, (logo_width, logo_height), interpolation=cv2.INTER_AREA)
                x, y = image.shape[1] - logo_width - 18, image.shape[0] - logo_height - 18
                if x >= 0 and y >= 0:
                    region = image[y:y + logo_height, x:x + logo_width]
                    if logo.ndim == 3 and logo.shape[2] == 4:
                        alpha = logo[:, :, 3:4].astype(np.float32) / 255.0 * 0.55
                        image[y:y + logo_height, x:x + logo_width] = np.clip(
                            region.astype(np.float32) * (1 - alpha) +
                            logo[:, :, :3].astype(np.float32) * alpha, 0, 255
                        ).astype(np.uint8)
                    else:
                        image[y:y + logo_height, x:x + logo_width] = cv2.addWeighted(
                            region, 0.55, logo, 0.45, 0
                        )
            return image

        self.preview_status.setText("Membuat pratinjau lokal…")
        start_worker(self.widget, render, on_result=self._show_preview)

    def _show_preview(self, image):
        pixmap = QPixmap.fromImage(image_to_qimage(image))
        self.preview.setPixmap(pixmap.scaled(
            self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation
        ))
        self.preview_status.setText("Pratinjau siap · watermark dan ukuran diterapkan.")

    def _export(self):
        if not self.source or not self.files:
            self.status.setText("Pilih folder yang berisi foto sebelum mengekspor.")
            return
        source = self.source
        files = list(self.files)
        destination = source / "_export"
        watermark = self.watermark.text().strip() or None
        style = self._style()
        logo_path = self.logo_path
        width, height = self.width.value() or None, self.height.value() or None
        output_format = self.format.currentText().lower()
        quality = self.quality.value()
        strip_metadata = self.strip_metadata.isChecked()
        self.run_button.setEnabled(False)
        self.status.setText("Mengekspor foto di proses latar…")

        def export():
            processor = ImageProcessor(source)
            return processor.batch_export(
                files, destination, quality, width, watermark, output_format,
                logo_path, style, height, strip_metadata,
            )

        thread = start_worker(
            self.widget, export,
            on_result=self._export_completed,
            on_finished=lambda: self.run_button.setEnabled(True),
        )

    def _export_completed(self, paths: list[Path]):
        if not paths:
            self.status.setText("Tidak ada file yang berhasil diekspor.")
            QMessageBox.warning(
                self.widget, "Ekspor kosong",
                "Proses selesai tetapi tidak menghasilkan file ekspor.",
            )
            return
        first_path = paths[0]
        self.status.setText(
            f"Selesai · {len(paths)} file diekspor ke {first_path.parent}"
        )
        message = QMessageBox(self.widget)
        message.setIcon(QMessageBox.Icon.Information)
        message.setWindowTitle("Batch export selesai")
        message.setText(
            f"{len(paths)} file berhasil diekspor.\nFile pertama: {first_path}"
        )
        message.setDetailedText(
            "File hasil export:\n" + "\n".join(str(path) for path in paths)
        )
        open_button = message.addButton(
            "📂 Buka Lokasi File", QMessageBox.ButtonRole.ActionRole
        )
        message.addButton(QMessageBox.StandardButton.Ok)
        message.exec()
        if message.clickedButton() is open_button:
            try:
                subprocess.Popen(
                    ["explorer", f"/select,{os.path.normpath(str(first_path))}"]
                )
            except OSError as exc:
                QMessageBox.warning(
                    self.widget, "Tidak dapat membuka lokasi",
                    f"File tersimpan, tetapi Explorer gagal dibuka: {exc}",
                )
