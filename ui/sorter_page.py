"""All-in-One Sorter with per-photo actions and background batch operations."""

from __future__ import annotations

import shutil
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QObject, QSize, Qt, QThread, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QMessageBox,
    QPushButton, QProgressBar, QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)

from core.ai_enhancer import AIEnhanceWorker, AIEnhancer
from core.analyzer import CATEGORIES, IMAGE_SUFFIXES, PhotoAnalysis, PhotoAnalyzer
from core.image_processor import ImageProcessor
from core.security_guard import SecurityGuard
from .common import HoverCard, choose_folder, image_to_qimage, page_header, start_worker


class SorterPage(QObject):
    scan_completed = Signal(int, int, int)

    def __init__(self, context: dict, parent=None):
        super().__init__(parent)
        self.context = context
        self.widget, self.layout = page_header(
            "Penyortir Foto", "Nilai kualitas dan kelompokkan foto langsung di perangkat ini."
        )
        self.layout.setSpacing(12)
        controls = QHBoxLayout()
        self.folder_label = QLabel("Pilih folder foto untuk memulai")
        self.pick = QPushButton("Pilih Folder")
        self.scan_button = QPushButton("◉  Pindai & Sortir")
        self.scan_button.setObjectName("primaryButton")
        self.scan_button.setEnabled(False)
        self.pick.clicked.connect(self._pick_folder)
        self.scan_button.clicked.connect(self._scan)
        controls.addWidget(self.folder_label, 1)
        controls.addWidget(self.pick)
        controls.addWidget(self.scan_button)
        self.layout.addLayout(controls)
        self.progress = QProgressBar()
        self.progress.hide()
        self.layout.addWidget(self.progress)
        self.status = QLabel("Siap · pilih folder, lalu mulai pemindaian.")
        self.layout.addWidget(self.status)
        self.tabs = QTabWidget()
        self.galleries: dict[str, QGridLayout] = {}
        self.card_widgets: dict[str, list[QWidget]] = {
            category: [] for category in CATEGORIES
        }
        self.gallery_widgets: dict[str, QWidget] = {}
        self.count_labels: dict[str, QLabel] = {}
        self.ai_buttons: list[QPushButton] = []
        self.trash_buttons: list[QPushButton] = []
        self.manual_button: QPushButton | None = None

        for category in CATEGORIES:
            tab = QWidget()
            box = QVBoxLayout(tab)
            box.setContentsMargins(12, 12, 12, 12)
            actions = QHBoxLayout()
            count = QLabel("0 foto")
            actions.addWidget(count, 1)
            if category == CATEGORIES[0]:
                self.manual_button = QPushButton("Lanjut Sortir Manual")
                self.manual_button.setObjectName("primaryButton")
                self.manual_button.clicked.connect(self._continue_manual)
                actions.addWidget(self.manual_button)
            elif category == CATEGORIES[1]:
                rescue_all = QPushButton("✨  AI Auto-Edit Semua")
                rescue_all.setObjectName("successButton")
                rescue_all.clicked.connect(lambda: self._enhance_all(False))
                actions.addWidget(rescue_all)
                self.ai_buttons.append(rescue_all)
                rescue_selected = QPushButton("✨ AI Auto-Edit Foto Terpilih")
                rescue_selected.setObjectName("successButton")
                rescue_selected.clicked.connect(self._enhance_selected)
                actions.addWidget(rescue_selected)
                self.ai_buttons.append(rescue_selected)
            elif category == CATEGORIES[2]:
                force_all = QPushButton("🔥  AI Paksa Edit (Force Recover)")
                force_all.setObjectName("warningButton")
                force_all.clicked.connect(lambda: self._enhance_all(True))
                actions.addWidget(force_all)
                trash = QPushButton("🗑️  Pindah ke Recycle Bin")
                trash.clicked.connect(self._trash_selected)
                actions.addWidget(trash)
                self.trash_buttons.append(trash)
                self.ai_buttons.append(force_all)
            box.addLayout(actions)
            manual_actions = QHBoxLayout()
            manual_actions.addWidget(QLabel("Pilih foto untuk aksi batch · setiap kartu bisa diedit atau dipindah kategori."))
            manual_actions.addStretch(1)
            box.addLayout(manual_actions)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            container = QWidget()
            grid = QGridLayout(container)
            grid.setContentsMargins(8, 8, 8, 8)
            grid.setSpacing(12)
            scroll.setWidget(container)
            box.addWidget(scroll, 1)
            self.galleries[category] = grid
            self.gallery_widgets[category] = container
            self.count_labels[category] = count
            self.tabs.addTab(tab, category)
        self.layout.addWidget(self.tabs, 1)
        self._results: dict[str, list[PhotoAnalysis]] = {category: [] for category in CATEGORIES}
        self._selected_paths: set[Path] = set()
        self._thumbnails: dict[Path, object] = {}
        self._photo_cards: dict[Path, QWidget] = {}
        self._ai_inflight_paths: set[Path] = set()
        self._ai_moved_count = 0
        self._ai_error = False
        self._ai_thread: QThread | None = None
        self._ai_worker: AIEnhanceWorker | None = None
        self.folder: Path | None = None

    def set_folder(self, folder: Path):
        safe_folder = folder.expanduser().resolve(strict=True)
        if not safe_folder.is_dir():
            raise NotADirectoryError(safe_folder)
        self.folder = safe_folder
        self.context["workspace"] = safe_folder
        remember_workspace = self.context.get("remember_workspace")
        if remember_workspace:
            remember_workspace(safe_folder, "sorter")
        else:
            remember_folder = self.context.get("remember_folder")
            if remember_folder:
                remember_folder(safe_folder)
        self.folder_label.setText(str(safe_folder))
        self.scan_button.setEnabled(True)
        self.tabs.setCurrentIndex(0)
        self._scan()

    def restore_folder(self, folder: Path):
        try:
            root = SecurityGuard.validate_path(folder, folder)
            if not root.is_dir():
                return
            category_folders = {
                category: SecurityGuard.validate_path(root / category, root)
                for category in CATEGORIES
            }
        except (OSError, ValueError, PermissionError) as exc:
            self.status.setText(f"Folder sesi sebelumnya tidak aman: {exc}")
            return
        if not all(directory.is_dir() for directory in category_folders.values()):
            return
        self.folder = root
        self.context["workspace"] = root
        self.folder_label.setText(str(root))
        self.scan_button.setEnabled(True)
        self._set_busy(True, "Memulihkan galeri dari folder kategori…")

        def load_categories():
            results: dict[str, list[tuple[PhotoAnalysis, object]]] = {
                category: [] for category in CATEGORIES
            }
            errors = []
            for category, directory in category_folders.items():
                for candidate in directory.rglob("*"):
                    try:
                        safe_path = SecurityGuard.validate_path(candidate, root)
                        if not safe_path.is_file() or safe_path.suffix.lower() not in IMAGE_SUFFIXES:
                            continue
                        raw = SecurityGuard.read_image_bytes(safe_path, root)
                        thumbnail = cv2.imdecode(
                            np.frombuffer(raw, np.uint8), cv2.IMREAD_REDUCED_COLOR_8
                        )
                        if thumbnail is None:
                            errors.append(f"{safe_path.name}: thumbnail decode failed")
                            continue
                        height, width = thumbnail.shape[:2]
                        scale = min(1.0, 360 / max(height, width))
                        if scale < 1:
                            thumbnail = cv2.resize(
                                thumbnail, None, fx=scale, fy=scale,
                                interpolation=cv2.INTER_AREA,
                            )
                        entry = PhotoAnalysis(
                            safe_path, category, ["Sesi dipulihkan"],
                            0.0, 0.0, 0.0, 0.0, "", 0.0,
                        )
                        results[category].append((entry, image_to_qimage(thumbnail)))
                    except (OSError, ValueError, PermissionError) as exc:
                        errors.append(str(exc))
            return results, errors

        def show_restored_results(result):
            self._show_results(result)
            total = sum(len(entries) for entries in self._results.values())
            self.status.setText(f"Sesi dipulihkan · {total} foto.")

        start_worker(
            self.widget, load_categories, on_result=show_restored_results,
            on_finished=lambda: self._set_busy(False),
        )

    def _pick_folder(self):
        folder = choose_folder(self.widget)
        if folder:
            self.set_folder(folder)

    def _scan(self):
        if not self.folder:
            return
        root = self.folder
        threshold = self.context.get("blur_threshold", 85)
        self._set_busy(True, "Memulai pemindaian kualitas…")

        def scan_and_sort(progress=None):
            analyzer = PhotoAnalyzer(root, threshold)
            results: dict[str, list[PhotoAnalysis]] = {category: [] for category in CATEGORIES}
            errors = []
            analyzed = []
            for entry in analyzer.scan(root):
                if isinstance(entry, Exception):
                    errors.append(str(entry))
                    continue
                relative_parts = entry.path.relative_to(root).parts
                existing_category = next(
                    (part for part in relative_parts if part in CATEGORIES), None
                )
                if existing_category:
                    entry.category = existing_category
                analyzed.append(entry)
                if progress:
                    progress.emit(len(analyzed), f"Menganalisis · {entry.path.name}")
            for seen, entry in enumerate(analyzed, 1):
                if progress:
                    progress.emit(seen, f"Mengurutkan · {entry.path.name}")
                category_dir = SecurityGuard.validate_path(root / entry.category, root)
                category_dir.mkdir(exist_ok=True)
                relative_parts = entry.path.relative_to(root).parts
                target = (
                    SecurityGuard.validate_path(entry.path, root)
                    if relative_parts and relative_parts[0] in CATEGORIES
                    else SecurityGuard.validate_path(category_dir / entry.path.name, root)
                )
                if entry.path.resolve() != target.resolve():
                    if target.exists():
                        suffix = 1
                        while target.exists():
                            target = SecurityGuard.validate_path(
                                category_dir / f"{entry.path.stem}_{suffix}{entry.path.suffix}", root
                            )
                            suffix += 1
                    shutil.move(str(entry.path), str(target))
                    entry.path = target
                raw = SecurityGuard.read_image_bytes(entry.path, root)
                thumbnail = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_REDUCED_COLOR_8)
                if thumbnail is None:
                    errors.append(f"{entry.path.name}: thumbnail decode failed")
                    continue
                height, width = thumbnail.shape[:2]
                scale = min(1.0, 360 / max(height, width))
                if scale < 1:
                    thumbnail = cv2.resize(thumbnail, None, fx=scale, fy=scale,
                                           interpolation=cv2.INTER_AREA)
                results[entry.category].append((entry, image_to_qimage(thumbnail)))
            return results, errors

        thread = start_worker(
            self.widget, scan_and_sort, on_result=self._show_results,
            on_progress=self._progress_update,
            on_finished=lambda: self._set_busy(False), pass_progress=True,
        )

    def _progress_update(self, value: int, message: str):
        self.progress.setRange(0, 0)
        self.status.setText(f"{message}  ·  {value} processed")

    def _set_busy(
        self, busy: bool, message: str | None = None, disable_cards: bool = True
    ):
        self.progress.setVisible(busy)
        self.pick.setEnabled(not busy)
        self.scan_button.setEnabled(not busy and self.folder is not None)
        for button in self.ai_buttons:
            button.setEnabled(not busy)
        for button in self.trash_buttons:
            button.setEnabled(not busy)
        if self.manual_button is not None:
            self.manual_button.setEnabled(not busy)
        if disable_cards:
            for grid in self.galleries.values():
                for index in range(grid.count()):
                    widget = grid.itemAt(index).widget()
                    if widget:
                        widget.setEnabled(not busy)
        if message:
            self.status.setText(message)

    @staticmethod
    def _badge_text(entry: PhotoAnalysis) -> str:
        reasons = [reason.lower() for reason in entry.reasons]
        if "ai enhanced" in reasons:
            return "[AI Enhanced]"
        if "sesi dipulihkan" in reasons:
            return "[Sesi Dipulihkan]"
        if any("motion blur" in reason for reason in reasons):
            return f"[Motion Blur • {round(entry.score)}%]"
        if any("subjek blur" in reason for reason in reasons):
            return f"[Subjek Blur • {round(entry.score)}%]"
        if any("arah lampu" in reason or "cahaya timpang" in reason for reason in reasons):
            return "[Cahaya Lampu Timpang]"
        if any("white balance" in reason or "warna lampu" in reason for reason in reasons):
            for tint in ("kuning", "biru", "magenta", "hijau"):
                if any(tint in reason for reason in reasons):
                    return f"[Warna Lampu {tint.capitalize()}/Cast]"
            return "[Warna Lampu / Cast]"
        if entry.category == CATEGORIES[0]:
            return f"[Tajam & Cahaya Seimbang • {round(entry.score)}%]"
        if any("gelap" in reason for reason in reasons):
            return "[Agak Gelap]"
        if any("terang" in reason or "overexposed" in reason for reason in reasons):
            return "[Overexposed]"
        return f"[Perlu rescue • {round(entry.score)}%]"

    def _show_results(self, result):
        results, errors = result
        self._results = {
            category: [entry for entry, _ in entries]
            for category, entries in results.items()
        }
        self._selected_paths.clear()
        self._thumbnails.clear()
        self._photo_cards.clear()
        for category, grid in self.galleries.items():
            self.card_widgets[category].clear()
            while grid.count():
                item = grid.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            entries = results.get(category, [])
            self.count_labels[category].setText(f"{len(entries)} foto")
            for index, (entry, thumbnail) in enumerate(entries):
                self._thumbnails[entry.path] = thumbnail
                tile = self._create_photo_card(entry, thumbnail)
                self.card_widgets[category].append(tile)
                self._photo_cards[entry.path] = tile
                grid.addWidget(tile, index // 3, index % 3)
        total = sum(len(entries) for entries in self._results.values())
        rescued = len(self._results[CATEGORIES[1]])
        severe = len(self._results[CATEGORIES[2]])
        message = f"Pemindaian selesai · {total} foto · {len(errors)} dilewati"
        self.status.setText(message)
        self.scan_completed.emit(total, rescued, severe)

    def _create_photo_card(self, entry: PhotoAnalysis, thumbnail) -> HoverCard:
        tile = HoverCard()
        tile.setProperty("image_path", str(entry.path))
        tile_layout = QVBoxLayout(tile)
        tile_layout.setContentsMargins(10, 10, 10, 10)
        preview = QLabel()
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview.setPixmap(QPixmap.fromImage(thumbnail).scaled(
            260, 155, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation
        ))
        tile_layout.addWidget(preview)
        check = QCheckBox(entry.path.name)
        check.toggled.connect(
            lambda checked, path=entry.path: self._set_selected(path, checked)
        )
        tile_layout.addWidget(check)
        badge = QLabel(f"{self._badge_text(entry)}   ·   {', '.join(entry.reasons)}")
        badge.setWordWrap(True)
        badge.setStyleSheet("color:#A9DFFF;font-weight:600;")
        tile_layout.addWidget(badge)
        buttons = QHBoxLayout()
        edit = QPushButton("🎨 Edit Manual")
        edit.setObjectName("compactButton")
        edit.clicked.connect(
            lambda checked=False, path=entry.path: self._send_path_to_studio(path)
        )
        move = QPushButton("Pindah")
        move.setObjectName("compactButton")
        move.clicked.connect(
            lambda checked=False, path=entry.path, button=move: self._choose_category(path, button)
        )
        buttons.addWidget(edit)
        buttons.addWidget(move)
        tile_layout.addLayout(buttons)
        return tile

    def _add_photo_card(self, category: str, entry: PhotoAnalysis, thumbnail):
        tile = self._create_photo_card(entry, thumbnail)
        self.card_widgets[category].append(tile)
        self._photo_cards[entry.path] = tile
        self._thumbnails[entry.path] = thumbnail
        self._reflow_grid(category)

    def _reflow_grid(self, category_key: str):
        grid_layout = self.galleries[category_key]
        for idx, widget in enumerate(self.card_widgets[category_key]):
            grid_layout.addWidget(widget, idx // 3, idx % 3)

    def _set_selected(self, path: Path, selected: bool):
        if selected:
            self._selected_paths.add(path)
        else:
            self._selected_paths.discard(path)

    def _send_path_to_studio(self, path: Path):
        if path in self._ai_inflight_paths:
            self.status.setText("Tunggu hingga foto selesai diproses AI.")
            return
        self.context["selected_image"] = path
        callback = self.context.get("show_page")
        if callback:
            callback(3)

    def _continue_manual(self):
        if not self.folder:
            return
        good_folder = SecurityGuard.validate_path(self.folder / CATEGORIES[0], self.folder)
        good_folder.mkdir(parents=True, exist_ok=True)
        callback = self.context.get("open_manual_sorter")
        if callback:
            callback(good_folder)

    def _choose_category(self, path: Path, button: QPushButton):
        menu = QMenu(button)
        for category in CATEGORIES:
            menu.addAction(category, lambda checked=False, target=category:
                           self.move_photo_category(path, target))
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def move_photo_category(self, path: Path, category: str):
        if not self.folder:
            return
        if path in self._ai_inflight_paths:
            self.status.setText("Tunggu hingga foto selesai diproses AI.")
            return
        if category not in CATEGORIES:
            raise ValueError(f"Kategori tidak dikenal: {category}")
        root = self.folder
        safe_path = SecurityGuard.validate_path(path, root)
        if not SecurityGuard.is_safe_path(safe_path, root):
            raise PermissionError(f"Path foto tidak aman: {safe_path}")
        if not safe_path.is_file():
            raise FileNotFoundError(safe_path)
        source_category = next(
            (name for name, entries in self._results.items()
             if any(entry.path == safe_path for entry in entries)),
            None,
        )
        entry = next(
            (item for item in self._results[source_category] if item.path == safe_path),
            None,
        ) if source_category else None
        thumbnail = self._thumbnails.get(safe_path)
        if source_category is None or entry is None or thumbnail is None:
            self.status.setText("Foto tidak ditemukan pada galeri saat ini.")
            return
        if source_category == category:
            return
        destination_dir = SecurityGuard.validate_path(root / category, root)
        destination_dir.mkdir(parents=True, exist_ok=True)
        if not SecurityGuard.is_safe_path(destination_dir, root):
            raise PermissionError(f"Folder tujuan tidak aman: {destination_dir}")
        destination = SecurityGuard.validate_path(destination_dir / safe_path.name, root)
        suffix = 1
        while destination.exists():
            destination = SecurityGuard.validate_path(
                destination_dir / f"{safe_path.stem}_{suffix}{safe_path.suffix}", root
            )
            suffix += 1
        if not SecurityGuard.is_safe_path(destination, root):
            raise PermissionError(f"Path tujuan tidak aman: {destination}")
        shutil.move(str(safe_path), str(destination))
        self._remove_gallery_card(source_category, safe_path)
        self._selected_paths.discard(safe_path)
        entry.path = destination
        entry.category = category
        self._results[category].append(entry)
        self._thumbnails[destination] = thumbnail
        self._add_photo_card(category, entry, thumbnail)
        self.count_labels[source_category].setText(
            f"{len(self._results[source_category])} foto"
        )
        self.count_labels[category].setText(f"{len(self._results[category])} foto")
        self.status.setText(f"{safe_path.name} dipindahkan ke {category}.")

    def _enhance_all(self, force: bool):
        category = CATEGORIES[2] if force else CATEGORIES[1]
        entries = list(self._results.get(category, []))
        self._start_enhancement(entries, force)

    def _enhance_selected(self):
        category = CATEGORIES[1]
        selected = self._selected_paths
        entries = [
            entry for entry in self._results[category] if entry.path in selected
        ]
        if not entries:
            self.status.setText("Pilih satu atau beberapa foto yang akan diperbaiki.")
            return
        self._start_enhancement(entries, False)

    def _start_enhancement(
        self, entries: list[PhotoAnalysis], force: bool
    ):
        if not entries:
            self.status.setText("Tidak ada foto dalam kategori ini.")
            return
        if not self.folder:
            return
        root = self.folder
        self._ai_inflight_paths = {entry.path for entry in entries}
        self._ai_moved_count = 0
        self._ai_error = False
        self._set_busy(
            True,
            "Menyiapkan pemulihan AI paksa…" if force else "Menyiapkan AI Auto-Edit…",
            disable_cards=False,
        )

        thread = QThread(self.widget)
        worker = AIEnhanceWorker(root, entries, force)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.photo_thumbnail_ready.connect(self._cache_ai_thumbnail)
        worker.photo_rescued.connect(self._photo_rescued)
        worker.progress.connect(self._enhance_progress)
        worker.failed.connect(self._enhance_failed)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(self._enhance_finished)
        thread.finished.connect(thread.deleteLater)
        self._ai_thread = thread
        self._ai_worker = worker
        thread.start()

    def _cache_ai_thumbnail(self, path: str, thumbnail):
        self._thumbnails[Path(path)] = thumbnail

    def _photo_rescued(self, old_path: str, new_path: str):
        old, new = Path(old_path), Path(new_path)
        source_category = next(
            (name for name, entries in self._results.items()
             if any(entry.path == old for entry in entries)),
            None,
        )
        if source_category is None:
            self.status.setText(f"File dipindah oleh AI, tetapi kartu tidak ditemukan: {old.name}")
            self._ai_inflight_paths.discard(old)
            return
        entry = next(item for item in self._results[source_category] if item.path == old)
        thumbnail = self._thumbnails.get(new)
        if thumbnail is None:
            self._ai_error = True
            self.status.setText(f"Pratinjau hasil AI tidak tersedia: {new.name}")
            self._ai_inflight_paths.discard(old)
            return
        self._remove_gallery_card(source_category, old)
        self._selected_paths.discard(old)
        entry.path = new
        entry.category = CATEGORIES[0]
        entry.reasons = ["AI Enhanced"]
        self._results[CATEGORIES[0]].append(entry)
        self._add_photo_card(CATEGORIES[0], entry, thumbnail)
        self._ai_inflight_paths.discard(old)
        self._ai_moved_count += 1
        self.count_labels[source_category].setText(
            f"{len(self._results[source_category])} foto"
        )
        self.count_labels[CATEGORIES[0]].setText(
            f"{len(self._results[CATEGORIES[0]])} foto"
        )

    def _remove_gallery_card(self, category: str, path: Path):
        grid = self.galleries[category]
        widget = self._photo_cards.pop(path, None)
        if widget:
            grid.removeWidget(widget)
            self.card_widgets[category].remove(widget)
            widget.deleteLater()
        self._reflow_grid(category)
        self._thumbnails.pop(path, None)
        self._results[category] = [
            entry for entry in self._results[category] if entry.path != path
        ]

    def _enhance_progress(self, value: int, total: int, filename: str):
        self.status.setText(f"Memperbaiki {value}/{total} · {filename}")

    def _enhance_failed(self, message: str):
        self._ai_error = True
        self.status.setText(f"Pemrosesan AI gagal: {message}")
        QMessageBox.critical(self.widget, "Operasi gagal", message)

    def _enhance_finished(self):
        self._ai_inflight_paths.clear()
        self._set_busy(False, disable_cards=False)
        if not self._ai_error:
            self.status.setText(
                f"AI selesai · {self._ai_moved_count} hasil dipindahkan ke {CATEGORIES[0]}."
            )
        self._ai_worker = None
        self._ai_thread = None

    def _enhance_one(self, path: Path, force: bool):
        if not self.folder:
            return
        root = self.folder
        self._set_busy(True, f"Memperbaiki · {path.name}")

        def enhance():
            enhancer = AIEnhancer(root)
            image = enhancer.force_recover(path) if force else enhancer.auto_rescue(path)
            destination = SecurityGuard.validate_path(
                path.with_name(f"{path.stem}_recovered.jpg"), root
            )
            return ImageProcessor(root).export(image, destination)

        thread = start_worker(
            self.widget, enhance,
            on_result=lambda output: self.status.setText(f"Salinan hasil pemulihan tersimpan · {output.name}"),
            on_finished=lambda: self._set_busy(False),
        )

    def _trash_selected(self):
        if not self.folder:
            return
        severe_paths = {entry.path for entry in self._results[CATEGORIES[2]]}
        targets = [path for path in self._selected_paths if path in severe_paths]
        if not targets:
            self.status.setText("Pilih satu atau beberapa foto rusak parah terlebih dahulu.")
            return
        answer = QMessageBox.question(
            self.widget, "Pindahkan ke Recycle Bin",
            f"Pindahkan {len(targets)} foto rusak parah yang dipilih ke Recycle Bin?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        root = self.folder

        def trash(progress=None):
            from send2trash import send2trash
            moved = []
            for index, path in enumerate(targets, 1):
                safe_path = SecurityGuard.validate_image(path, root)
                send2trash(str(safe_path))
                moved.append(path)
                if progress:
                    progress.emit(index, f"Memindahkan ke Recycle Bin · {path.name}")
            return moved

        self._set_busy(True, "Memindahkan foto yang dipilih ke Recycle Bin…")
        thread = start_worker(
            self.widget, trash,
            on_result=self._trash_completed,
            on_progress=self._progress_update,
            on_finished=lambda: self._set_busy(False), pass_progress=True,
        )

    def _trash_completed(self, moved):
        self.status.setText(f"{len(moved)} foto dipindahkan ke Recycle Bin.")
        self._scan()
