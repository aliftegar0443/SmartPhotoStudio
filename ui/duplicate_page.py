"""Duplicate/burst scanner with side-by-side comparison and safe trash."""

from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QListWidget, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from core.analyzer import PhotoAnalyzer
from core.security_guard import SecurityGuard
from .common import choose_folder, image_to_qimage, page_header, start_worker


class DuplicatePage:
    def __init__(self, context: dict, parent=None):
        self.context = context
        self.widget, self.layout = page_header(
            "Bersihkan Duplikat", "Cari foto kembar atau burst memakai perceptual hash lokal."
        )
        controls = QHBoxLayout()
        self.path_label = QLabel("Pilih folder foto")
        self.choose_button = QPushButton("Pilih Folder")
        self.scan_button = QPushButton("Pindai Duplikat")
        self.delete_button = QPushButton("Hapus Grup Terpilih")
        self.auto_delete_button = QPushButton("Hapus Duplikat Otomatis")
        self.auto_delete_button.setObjectName("warningButton")
        self.status = QLabel("Duplikat terbaik akan dipertahankan berdasarkan ketajaman dan skor.")
        self.choose_button.clicked.connect(self._choose)
        self.scan_button.clicked.connect(self._scan)
        self.delete_button.clicked.connect(self._delete)
        self.auto_delete_button.clicked.connect(self._delete_all_automatically)
        controls.addWidget(self.path_label, 1)
        controls.addWidget(self.choose_button)
        controls.addWidget(self.scan_button)
        controls.addWidget(self.delete_button)
        controls.addWidget(self.auto_delete_button)
        self.layout.addLayout(controls)
        self.layout.addWidget(self.status)
        compare = QHBoxLayout()
        self.left = QLabel("Foto A")
        self.right = QLabel("Foto B")
        for widget in (self.left, self.right):
            widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
            widget.setMinimumSize(300, 240)
            widget.setStyleSheet("background:#08090c;")
            compare.addWidget(widget)
        self.layout.addLayout(compare)
        self.groups_list = QListWidget()
        self.groups_list.currentRowChanged.connect(self._show_group)
        self.layout.addWidget(self.groups_list)
        self.groups = []
        self.folder: Path | None = None

    def _choose(self):
        folder = choose_folder(
            self.widget, "Pilih folder foto",
        )
        if folder:
            self.folder = folder
            self.context["workspace"] = folder
            self.path_label.setText(str(folder))

    def _scan(self):
        if not self.folder:
            self.status.setText("Pilih folder sebelum memindai.")
            return
        folder = self.folder
        self._set_busy(True)
        self.status.setText("Memindai foto untuk mencari duplikat…")

        def scan():
            return PhotoAnalyzer(folder).find_duplicates(folder)
        start_worker(
            self.widget, scan, on_result=self._display,
            on_finished=lambda: self._set_busy(False),
        )

    def _display(self, groups):
        self.groups = [PhotoAnalyzer.rank_duplicate_group(group) for group in groups]
        self.groups_list.clear()
        for index, group in enumerate(self.groups, 1):
            self.groups_list.addItem(f"Grup {index}: {len(group)} foto — " +
                                     f"terbaik: {group[0].path.name} — " +
                                     ", ".join(item.path.name for item in group[1:]))
        if self.groups:
            self.groups_list.setCurrentRow(0)
            self.status.setText(
                f"Ditemukan {len(self.groups)} grup · "
                f"{sum(len(group) - 1 for group in self.groups)} foto duplikat."
            )
        else:
            self.status.setText("Tidak ditemukan foto duplikat.")

    def _show_group(self, index):
        if index < 0 or index >= len(self.groups) or not self.folder:
            return
        pair = self.groups[index][:2]
        workspace = self.folder

        def load():
            output = []
            for item in pair:
                data = SecurityGuard.read_image_bytes(item.path, workspace)
                image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_REDUCED_COLOR_8)
                if image is None:
                    raise ValueError(f"Tidak dapat membuat preview: {item.path.name}")
                output.append(image_to_qimage(image))
            return output
        def show(data):
            from PySide6.QtGui import QPixmap
            for widget, raw in zip((self.left, self.right), data):
                pix = QPixmap.fromImage(raw)
                widget.setPixmap(pix.scaled(widget.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))
        start_worker(self.widget, load, on_result=show)

    def _delete(self):
        selected = self.groups_list.currentRow()
        if selected < 0 or not self.groups or not self.folder:
            return
        duplicates = self.groups[selected][1:]
        if not duplicates:
            return
        answer = QMessageBox.question(
            self.widget, "Hapus duplikat grup",
            f"Simpan foto terbaik dan pindahkan {len(duplicates)} duplikat ke Recycle Bin?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._trash_duplicates([duplicates], "Grup duplikat dibersihkan.")

    def _delete_all_automatically(self):
        if not self.groups or not self.folder:
            self.status.setText("Pindai folder terlebih dahulu; belum ada grup duplikat.")
            return
        duplicate_count = sum(len(group) - 1 for group in self.groups)
        answer = QMessageBox.question(
            self.widget,
            "Hapus Duplikat Otomatis",
            f"Simpan 1 foto paling tajam pada setiap grup dan pindahkan "
            f"{duplicate_count} file duplikat ke Recycle Bin?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._trash_duplicates(list(self.groups), "Semua grup duplikat sudah dibersihkan.")

    def _trash_duplicates(self, groups, success_message: str):
        if not self.folder:
            return
        workspace = self.folder
        targets = [
            item.path
            for group in groups
            for item in PhotoAnalyzer.rank_duplicate_group(group)[1:]
        ]
        self._pending_trash_message = success_message
        self._set_busy(True)
        self.status.setText(f"Memindahkan {len(targets)} duplikat ke Recycle Bin…")

        def trash():
            from send2trash import send2trash

            moved = []
            for path in targets:
                safe_path = SecurityGuard.validate_image(path, workspace)
                send2trash(str(safe_path))
                moved.append(safe_path)
            return moved

        start_worker(
            self.widget, trash, on_result=self._trash_completed,
            on_finished=self._trash_finished,
        )

    def _trash_completed(self, moved):
        self.status.setText(
            f"{self._pending_trash_message} {len(moved)} file dipindahkan."
        )

    def _trash_finished(self):
        self._set_busy(False)
        self._scan()

    def _set_busy(self, busy: bool):
        self.choose_button.setEnabled(not busy)
        self.scan_button.setEnabled(not busy)
        self.delete_button.setEnabled(not busy)
        self.auto_delete_button.setEnabled(not busy)
