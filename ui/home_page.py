"""Functional, character-led Smart Photo Studio dashboard."""

from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QFileDialog, QBoxLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget,
    QPushButton, QScrollArea, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

from core.path_helper import resource_path
from core.database import APP_ROOT
from core.security_guard import SecurityGuard
from .common import HoverCard, choose_folder, page_header


class HomeSignals(QObject):
    navigate = Signal(int)
    open_folder = Signal(str)


class _ResponsiveScrollArea(QScrollArea):
    viewport_resized = Signal(int)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.viewport_resized.emit(self.viewport().width())


class MascotDisplay(QWidget):
    """Responsive image display for a locally supplied character image."""

    def __init__(self, image_path: Path, parent=None):
        super().__init__(parent)
        self.setMinimumSize(210, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.image_label = QLabel("Pilih gambar karakter lokal", self)
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setWordWrap(True)
        self.image_label.setStyleSheet(
            "QLabel { color:#9BB4D0; background:#0B111C; "
            "border:1px solid #263B5B; border-radius:14px; padding:8px; }"
        )
        self.image_label.setGeometry(self.rect())
        self.image_path = image_path
        if image_path.is_file():
            self.set_character(image_path)
        self.setToolTip(str(image_path))

    def set_character(self, path: Path):
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            return False
        self.image_path = path
        self._source_pixmap = pixmap
        self.setToolTip(str(path))
        self.image_label.setText("")
        self._refresh_pixmap()
        return True

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.image_label.setGeometry(self.rect())
        self._refresh_pixmap()

    def _refresh_pixmap(self):
        source = getattr(self, "_source_pixmap", None)
        if source is None or source.isNull():
            return
        self.image_label.setPixmap(source.scaled(
            self.image_label.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ))


class HomePage:
    def __init__(self, context: dict, parent=None):
        self.context = context
        self.signals = HomeSignals(parent)
        self.widget, self.layout = page_header(
            "Beranda Studio", "Atur, pulihkan, dan edit koleksi foto lokal dalam satu alur kerja."
        )
        for index in range(2):
            header_label = self.layout.itemAt(index).widget()
            header_label.setWordWrap(True)
            header_label.setMinimumWidth(0)
            header_label.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
        self.layout.setSpacing(14)

        scroll = _ResponsiveScrollArea(self.widget)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { border:0; background:transparent; }")
        content = QWidget()
        self._content_widget = content
        content.setMinimumWidth(0)
        content.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 8, 8, 8)
        content_layout.setSpacing(14)
        scroll.setWidget(content)
        self.layout.addWidget(scroll, 1)

        hero = QFrame()
        hero.setObjectName("heroBanner")
        hero.setMinimumWidth(0)
        hero.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        hero_layout = QHBoxLayout(hero)
        self._hero_layout = hero_layout
        hero_layout.setContentsMargins(22, 18, 22, 18)
        hero_layout.setSpacing(18)
        copy = QVBoxLayout()
        badge = QLabel("SMART PHOTO STUDIO   /   OFFLINE WORKSPACE")
        badge.setStyleSheet("color:#7DD3FC;font-size:11px;font-weight:700;letter-spacing:1px;")
        badge.setWordWrap(True)
        badge.setMinimumWidth(0)
        title = QLabel("Studio foto kreatif,\nsemuanya di satu tempat.")
        title.setStyleSheet("font-size:27px;font-weight:750;color:#F4F7FF;")
        title.setWordWrap(True)
        subtitle = QLabel("Penyortiran cerdas, perbaikan lokal, dan kontrol edit yang praktis.")
        subtitle.setStyleSheet("color:#A8B6C9;font-size:14px;")
        subtitle.setWordWrap(True)
        launch = QPushButton("Buka Penyortir")
        launch.setObjectName("primaryButton")
        launch.clicked.connect(lambda: self.signals.navigate.emit(1))
        copy.addWidget(badge)
        copy.addWidget(title)
        copy.addWidget(subtitle)
        copy.addSpacing(4)
        copy.addWidget(launch, 0, Qt.AlignmentFlag.AlignLeft)
        copy.addStretch(1)
        hero_layout.addLayout(copy, 1)

        mascot_column = QVBoxLayout()
        asset_path = Path(resource_path("assets/anime_mascot.png"))
        database = self.context.get("database")
        saved_mascot = database.get_setting("mascot_image_path") if database else None
        mascot_error = None
        if saved_mascot:
            candidate = Path(saved_mascot)
            try:
                if not candidate.is_file():
                    raise FileNotFoundError(candidate)
                if not SecurityGuard.is_safe_path(candidate, APP_ROOT):
                    raise PermissionError(f"Path karakter tersimpan tidak aman: {candidate}")
                SecurityGuard.validate_image(candidate, APP_ROOT)
                asset_path = candidate.resolve()
            except (OSError, ValueError, PermissionError) as exc:
                mascot_error = str(exc)
        self.mascot = MascotDisplay(asset_path)
        mascot_column.addWidget(self.mascot, 1)
        change_character = QPushButton("Ganti Karakter")
        change_character.setObjectName("compactButton")
        change_character.clicked.connect(self._choose_character)
        mascot_column.addWidget(change_character, 0, Qt.AlignmentFlag.AlignRight)
        hero_layout.addLayout(mascot_column, 0)
        content_layout.addWidget(hero)

        section_title = QLabel("FITUR STUDIO")
        section_title.setStyleSheet("color:#A5B4C7;font-weight:700;letter-spacing:1px;")
        content_layout.addWidget(section_title)
        grid = QGridLayout()
        grid.setSpacing(12)
        self._feature_tiles = []
        modules = [
            ("◉", "Penyortir Foto", "Nilai kualitas dan kelompokkan foto.", "SORTIR", 1, "Buka Penyortir"),
            ("✧", "Darkroom Studio", "Atur cahaya, warna, dan detail.", "EDIT", 3, "Mulai Edit Manual"),
            ("⧉", "Bersihkan Duplikat", "Temukan foto kembar dan burst.", "RAPIKAN", 4, "Bersihkan Duplikat"),
            ("↗", "Export & Watermark", "Atur ukuran, tanda air, dan format.", "EXPORT", 5, "Export & Watermark"),
        ]
        for index, (icon, name, description, category, page, action_text) in enumerate(modules):
            tile = HoverCard()
            tile.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            tile_layout = QVBoxLayout(tile)
            tile_layout.setContentsMargins(18, 16, 18, 16)
            tile_layout.setSpacing(10)
            meta = QLabel(f"{icon}   {category}")
            meta.setStyleSheet("color:#60A5FA;font-size:11px;font-weight:700;")
            tile_layout.addWidget(meta)
            title_label = QLabel(name)
            title_label.setStyleSheet("font-size:17px;font-weight:700;color:#F4F7FF;")
            title_label.setWordWrap(True)
            title_label.setMinimumWidth(0)
            tile_layout.addWidget(title_label)
            description_label = QLabel(description)
            description_label.setWordWrap(True)
            tile_layout.addWidget(description_label)
            tile_layout.addStretch(1)
            button = QPushButton(action_text)
            button.setObjectName("primaryButton" if page == 1 else "compactButton")
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            button.clicked.connect(
                lambda checked=False, target=page: self.signals.navigate.emit(target)
            )
            tile_layout.addWidget(button)
            grid.addWidget(tile, index // 2, index % 2)
            self._feature_tiles.append(tile)
        self._feature_grid = grid
        content_layout.addLayout(grid)

        lower = QHBoxLayout()
        stats_card = HoverCard()
        stats_card.setMinimumWidth(0)
        stats_layout = QVBoxLayout(stats_card)
        stats_layout.addWidget(QLabel("RINGKASAN SESI"))
        self.stats = QLabel("Belum ada pemindaian")
        if mascot_error:
            self.stats.setText(f"Karakter tersimpan tidak dapat dimuat: {mascot_error}")
        self.stats.setStyleSheet("font-size:17px;font-weight:700;color:#DCEEFF;")
        self.stats.setWordWrap(True)
        self.stats.setMinimumWidth(0)
        stats_layout.addWidget(self.stats)
        local_note = QLabel("Semua proses berjalan lokal di perangkat ini.")
        local_note.setWordWrap(True)
        stats_layout.addWidget(local_note)
        workspace_card = HoverCard()
        workspace_card.setMinimumWidth(0)
        workspace_layout = QVBoxLayout(workspace_card)
        workspace_layout.addWidget(QLabel("FOLDER TERAKHIR"))
        self.recent = QListWidget()
        self.recent.setMinimumWidth(0)
        self.recent.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.recent.itemClicked.connect(
            lambda item: self.signals.open_folder.emit(item.text())
        )
        if database:
            for folder in database.get_recent_folders():
                if Path(folder).is_dir():
                    self.recent.addItem(folder)
        workspace_layout.addWidget(self.recent, 1)
        controls = QHBoxLayout()
        self._folder_controls_layout = controls
        self.folder_label = QLabel("Folder kerja belum dipilih")
        if self.context.get("workspace"):
            self.folder_label.setText(str(self.context["workspace"]))
        self.folder_label.setWordWrap(True)
        self.folder_label.setMinimumWidth(0)
        self.folder_button = QPushButton("Pilih Folder Kerja")
        self.folder_button.setObjectName("compactButton")
        self.folder_button.clicked.connect(self._select_folder)
        controls.addWidget(self.folder_label, 1)
        controls.addWidget(self.folder_button)
        workspace_layout.addLayout(controls)
        workspace_layout.addWidget(QLabel("Sensitivitas ketajaman sortir"))
        self.sensitivity = QSlider(Qt.Orientation.Horizontal)
        self.sensitivity.setRange(20, 300)
        try:
            saved_sensitivity = int(
                database.get_setting("sorter_sensitivity", "85") if database else 85
            )
        except (TypeError, ValueError):
            saved_sensitivity = 85
        self.sensitivity.setValue(saved_sensitivity)
        self.context["blur_threshold"] = float(self.sensitivity.value())
        self.sensitivity.valueChanged.connect(
            lambda value: self.context.update({"blur_threshold": float(value)})
        )
        workspace_layout.addWidget(self.sensitivity)
        lower.addWidget(stats_card, 1)
        lower.addWidget(workspace_card, 2)
        self._lower_layout = lower
        content_layout.addLayout(lower)
        content_layout.addStretch(1)
        scroll.viewport_resized.connect(self._update_responsive_layout)
        self._update_responsive_layout(scroll.viewport().width())

    def _update_responsive_layout(self, width: int):
        self._hero_layout.setDirection(
            QBoxLayout.Direction.TopToBottom
            if width < 840 else QBoxLayout.Direction.LeftToRight
        )
        self._lower_layout.setDirection(
            QBoxLayout.Direction.TopToBottom
            if width < 900 else QBoxLayout.Direction.LeftToRight
        )
        self._folder_controls_layout.setDirection(
            QBoxLayout.Direction.TopToBottom
            if width < 500 else QBoxLayout.Direction.LeftToRight
        )
        columns = 1 if width < 820 else 2
        for index, tile in enumerate(self._feature_tiles):
            self._feature_grid.removeWidget(tile)
            self._feature_grid.addWidget(tile, index // columns, index % columns)
        self._hero_layout.invalidate()
        self._folder_controls_layout.invalidate()
        self._lower_layout.invalidate()
        self._feature_grid.invalidate()
        self._content_widget.updateGeometry()

    def _choose_character(self):
        path, _ = QFileDialog.getOpenFileName(
            self.widget, "Pilih gambar karakter", str(Path.home()),
            "Gambar (*.png *.jpg *.jpeg *.webp)",
        )
        if path:
            try:
                source = Path(path).expanduser().resolve(strict=True)
                source_root = source.parent.resolve(strict=True)
                safe_source = SecurityGuard.validate_image(source, source_root)
                raw = SecurityGuard.read_image_bytes(safe_source, source_root)
                image = QImage.fromData(raw)
                if image.isNull():
                    raise ValueError("File karakter tidak dapat dibuka sebagai gambar.")
                app_root = APP_ROOT.resolve(strict=True)
                destination = SecurityGuard.validate_path(
                    app_root / "assets" / "anime_mascot.png", app_root
                )
                if not SecurityGuard.is_safe_path(destination, app_root):
                    raise PermissionError(f"Path karakter tidak aman: {destination}")
                destination.parent.mkdir(parents=True, exist_ok=True)
                if not image.save(str(destination), "PNG"):
                    raise OSError(
                        "Gagal menyimpan gambar karakter ke assets/anime_mascot.png."
                    )
                SecurityGuard.validate_image(destination, app_root)
                if not self.mascot.set_character(destination):
                    raise ValueError("File karakter tidak dapat dibuka sebagai gambar.")
                database = self.context.get("database")
                if database:
                    database.set_setting("mascot_image_path", str(destination))
            except (OSError, ValueError, PermissionError) as exc:
                self.stats.setText(str(exc))

    def _select_folder(self):
        selected = choose_folder(self.widget, "Pilih folder kerja")
        if selected:
            self.context["workspace"] = selected
            self.folder_label.setText(str(selected))
            remember_workspace = self.context.get("remember_workspace")
            if remember_workspace:
                remember_workspace(selected, "home")
            else:
                self._remember_folder(selected)

    def _remember_folder(self, folder: Path):
        value = str(folder)
        for index in range(self.recent.count() - 1, -1, -1):
            if self.recent.item(index).text() == value:
                self.recent.takeItem(index)
        self.recent.insertItem(0, value)
        while self.recent.count() > 10:
            self.recent.takeItem(self.recent.count() - 1)

    def record_scan(self, total: int, rescued: int, severe: int):
        self.stats.setText(f"{total} foto · {rescued} bisa diselamatkan · {severe} rusak parah")
