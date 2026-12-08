"""Reversible, keyboard-friendly manual photo review."""

from __future__ import annotations

import shutil
import json
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import Qt, QSize, QTimer, Signal
from PySide6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout,
    QLabel, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QToolButton,
    QVBoxLayout, QWidget,
)

from core.analyzer import IMAGE_SUFFIXES
from core.gamepad_controller import XboxGamepadWorker
from core.security_guard import SecurityGuard
from .common import HoverCard, image_to_qimage, start_worker


class PreviewLabel(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.source_image = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(480, 360)
        self.setText("Pilih foto dari galeri untuk melihat pratinjau.")

    def set_image(self, image):
        self.source_image = image
        self._refresh_pixmap()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh_pixmap()

    def _refresh_pixmap(self):
        if self.source_image is None or self.source_image.isNull():
            return
        self.setPixmap(QPixmap.fromImage(self.source_image).scaled(
            self.size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ))


class FullscreenPhotoLabel(QLabel):
    double_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.source_image = None
        self.zoomed = False
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(1, 1)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.setText("Pilih foto dari galeri untuk melihat pratinjau.")

    def set_image(self, image):
        self.source_image = image
        self.setText("")
        if self.zoomed:
            self.setMinimumSize(image.size())
            self.resize(image.size())
        self._refresh_pixmap()

    def clear_image(self, text: str):
        self.source_image = None
        self.zoomed = False
        self.setMinimumSize(1, 1)
        self.setPixmap(QPixmap())
        self.setText(text)

    def set_zoomed(self, zoomed: bool):
        self.zoomed = zoomed
        if zoomed and self.source_image is not None:
            self.setMinimumSize(self.source_image.size())
            self.resize(self.source_image.size())
        else:
            self.setMinimumSize(1, 1)
            if self.parentWidget():
                self.resize(self.parentWidget().size())
        self._refresh_pixmap()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh_pixmap()

    def mouseDoubleClickEvent(self, event):
        self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)

    def _refresh_pixmap(self):
        if self.source_image is None or self.source_image.isNull():
            return
        pixmap = QPixmap.fromImage(self.source_image)
        if not self.zoomed:
            pixmap = pixmap.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        self.setPixmap(pixmap)


class RevealHudButton(QPushButton):
    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(0.45)
        self.setGraphicsEffect(self._opacity)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet(
            "QPushButton { color:#E7F5FF; background:rgba(11,15,25,0.82); "
            "border:1px solid rgba(148,163,184,0.5); border-radius:16px; "
            "padding:8px 12px; font-weight:600; }"
            "QPushButton:hover { border-color:#38BDF8; }"
        )

    def enterEvent(self, event):
        self._opacity.setOpacity(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._opacity.setOpacity(0.45)
        super().leaveEvent(event)


class ManualSorterPage(QWidget):
    def __init__(self, context: dict, parent=None):
        super().__init__(parent)
        self.setObjectName("manualSorterPage")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.context = context
        self.widget = self
        self.page_layout = QVBoxLayout(self)
        self.page_layout.setContentsMargins(26, 22, 26, 22)
        self.page_title = QLabel("Sortir Manual")
        self.page_title.setObjectName("pageTitle")
        self.page_layout.addWidget(self.page_title)
        self.page_description = QLabel(
            "Tinjau foto satu per satu; penghapusan dapat dipulihkan dari folder _delete."
        )
        self.page_layout.addWidget(self.page_description)
        self.page_layout.setSpacing(12)
        self.folder: Path | None = None
        self.photos: list[Path] = []
        self.thumbnails = {}
        self._gallery_tiles: dict[Path, HoverCard] = {}
        self._highlighted_path: Path | None = None
        self.delete_count = 0
        self.undo_stack: list[tuple[Path, Path]] = []
        self.current_path: Path | None = None
        self._pending_restore_index: int | None = None
        self._delete_to_gallery = False
        self._fullscreen_active = False
        self._hud_hidden = False
        self._busy = False
        self._preview_busy = False
        self._preview_pending: Path | None = None
        self._preferred_path: Path | None = None

        self.gamepad_status_widget = QWidget()
        gamepad_status_row = QHBoxLayout(self.gamepad_status_widget)
        self.gamepad_status = QLabel("🎮 Gamepad Tidak Terdeteksi")
        self.gamepad_status.setStyleSheet(
            "color:#A8B3C5;background:#202632;border:1px solid #3B4658;"
            "border-radius:10px;padding:6px 10px;font-weight:700;"
        )
        self.gamepad_legend = QLabel(
            "[◀/▶] Geser • [A] Perbesar/Zoom • [L3/R3] Layar Penuh • "
            "[X/B] Hapus • [Y] Undo • [View/Menu] Kembali"
        )
        self.gamepad_legend.setStyleSheet("color:#9BB4D0;")
        gamepad_status_row.addWidget(self.gamepad_status)
        gamepad_status_row.addWidget(self.gamepad_legend, 1)
        self.page_layout.addWidget(self.gamepad_status_widget)

        self.controls_widget = QWidget()
        controls = QHBoxLayout(self.controls_widget)
        self.folder_label = QLabel("Folder kerja belum dipilih")
        self.choose_button = QPushButton("📂 Pilih Folder")
        self.choose_button.clicked.connect(self._choose_folder)
        self.undo_button = QPushButton("↩ Undo Hapus (Ctrl+Z)")
        self.undo_button.clicked.connect(self._undo_delete)
        self.undo_button.setEnabled(False)
        controls.addWidget(self.folder_label, 1)
        controls.addWidget(self.choose_button)
        controls.addWidget(self.undo_button)
        self.page_layout.addWidget(self.controls_widget)

        self.status = QLabel("Pilih folder foto untuk mulai sortir.")
        self.page_layout.addWidget(self.status)
        self._normal_page_widgets = [
            self.page_title,
            self.page_description,
            self.gamepad_status_widget,
            self.controls_widget,
            self.status,
        ]

        self.views = QStackedWidget()
        self.gallery_page = QWidget()
        gallery_layout = QVBoxLayout(self.gallery_page)
        gallery_layout.setContentsMargins(0, 0, 0, 0)
        counters = QHBoxLayout()
        self.remaining_label = QLabel("0 foto tersisa")
        self.deleted_label = QLabel("0 foto di _delete")
        counters.addWidget(self.remaining_label)
        counters.addStretch(1)
        counters.addWidget(self.deleted_label)
        gallery_layout.addLayout(counters)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(8, 8, 8, 8)
        self.grid.setSpacing(12)
        scroll.setWidget(self.grid_host)
        gallery_layout.addWidget(scroll, 1)
        self.views.addWidget(self.gallery_page)

        self.preview_page = QWidget()
        preview_layout = QVBoxLayout(self.preview_page)
        preview_controls = QHBoxLayout()
        self.back_button = QPushButton("← Kembali ke Galeri")
        self.back_button.clicked.connect(self._show_gallery)
        self.previous_button = QPushButton("← Foto Sebelumnya")
        self.previous_button.clicked.connect(lambda: self._navigate(-1))
        self.next_button = QPushButton("Foto Berikutnya →")
        self.next_button.clicked.connect(lambda: self._navigate(1))
        self.fullscreen_button = QPushButton("⛶ Layar Penuh (F11)")
        self.fullscreen_button.clicked.connect(self._toggle_fullscreen)
        self.delete_button = QPushButton("🗑️ Hapus Foto (Del)")
        self.delete_button.setObjectName("dangerButton")
        self.delete_button.clicked.connect(self._delete_current)
        preview_controls.addWidget(self.back_button)
        preview_controls.addWidget(self.previous_button)
        preview_controls.addWidget(self.next_button)
        preview_controls.addWidget(self.fullscreen_button)
        preview_controls.addStretch(1)
        preview_controls.addWidget(self.delete_button)
        preview_layout.addLayout(preview_controls)
        self.preview_caption = QLabel("")
        self.preview_caption.setStyleSheet("color:#9BB4D0;font-weight:600;")
        preview_layout.addWidget(self.preview_caption)
        self.preview_label = PreviewLabel()
        preview_layout.addWidget(self.preview_label, 1)
        self.views.addWidget(self.preview_page)

        self.fullscreen_page = QWidget()
        self.fullscreen_page.setStyleSheet("background:#05070B;")
        fullscreen_layout = QGridLayout(self.fullscreen_page)
        fullscreen_layout.setContentsMargins(0, 0, 0, 0)
        self.fullscreen_scroll = QScrollArea()
        self.fullscreen_scroll.setObjectName("loupeScroll")
        self.fullscreen_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.fullscreen_scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.fullscreen_scroll.setWidgetResizable(True)
        self.fullscreen_scroll.setStyleSheet(
            "QScrollArea#loupeScroll { border:0; background:#05070B; }"
        )
        self.fullscreen_scroll.viewport().setStyleSheet("background:#05070B;")
        self.fullscreen_photo = FullscreenPhotoLabel()
        self.fullscreen_photo.setStyleSheet("background:#05070B;color:#A8B6C9;")
        self.fullscreen_scroll.setWidget(self.fullscreen_photo)
        fullscreen_layout.addWidget(self.fullscreen_scroll, 0, 0)

        self.fullscreen_hud = QFrame()
        self.fullscreen_hud.setObjectName("fullscreenHud")
        self.fullscreen_hud.setMaximumWidth(1200)
        self.fullscreen_hud.setStyleSheet(
            "QFrame#fullscreenHud { background-color:rgba(11,15,25,0.82); "
            "border:1px solid rgba(148,163,184,0.42); border-radius:12px; }"
        )
        hud_layout = QVBoxLayout(self.fullscreen_hud)
        hud_layout.setContentsMargins(14, 10, 14, 10)
        hud_layout.setSpacing(8)
        hud_info = QHBoxLayout()
        self.fullscreen_caption = QLabel("Belum ada foto dipilih")
        self.fullscreen_caption.setStyleSheet("color:#F1F7FF;font-weight:700;")
        self.fullscreen_zoom_status = QLabel("Fit")
        self.fullscreen_zoom_status.setStyleSheet("color:#7DD3FC;font-weight:700;")
        self.fullscreen_gamepad_status = QLabel("🎮 Gamepad Tidak Terdeteksi")
        self.fullscreen_gamepad_status.setStyleSheet("color:#A8B3C5;font-weight:600;")
        hud_info.addWidget(self.fullscreen_caption, 1)
        hud_info.addWidget(self.fullscreen_zoom_status)
        hud_info.addWidget(self.fullscreen_gamepad_status)
        hud_layout.addLayout(hud_info)

        hud_actions = QHBoxLayout()
        self.fullscreen_previous_button = QPushButton("◀ Sebelumnya")
        self.fullscreen_previous_button.clicked.connect(lambda: self._navigate(-1))
        self.fullscreen_next_button = QPushButton("▶ Berikutnya")
        self.fullscreen_next_button.clicked.connect(lambda: self._navigate(1))
        self.fullscreen_delete_button = QPushButton("🗑️ Hapus ke _delete (Del)")
        self.fullscreen_delete_button.setObjectName("dangerButton")
        self.fullscreen_delete_button.clicked.connect(self._delete_current)
        self.fullscreen_undo_button = QPushButton("↩ Undo (Ctrl+Z)")
        self.fullscreen_undo_button.clicked.connect(self._undo_delete)
        self.fullscreen_exit_button = QPushButton("✕ Keluar Layar Penuh (Esc)")
        self.fullscreen_exit_button.clicked.connect(self._exit_fullscreen)
        self.hide_hud_button = QPushButton("👁️ Sembunyikan (H)")
        self.hide_hud_button.setObjectName("compactButton")
        self.hide_hud_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hide_hud_button.clicked.connect(self._toggle_hud)
        for button in (
            self.fullscreen_previous_button,
            self.fullscreen_next_button,
            self.fullscreen_delete_button,
            self.fullscreen_undo_button,
            self.fullscreen_exit_button,
            self.hide_hud_button,
        ):
            hud_actions.addWidget(button)
        hud_layout.addLayout(hud_actions)
        self.fullscreen_previous_button.setEnabled(False)
        self.fullscreen_next_button.setEnabled(False)
        self.fullscreen_delete_button.setEnabled(False)
        self.fullscreen_undo_button.setEnabled(False)

        hud_overlay = QWidget()
        hud_overlay.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        hud_overlay_layout = QHBoxLayout(hud_overlay)
        hud_overlay_layout.setContentsMargins(20, 0, 20, 20)
        hud_overlay_layout.addWidget(self.fullscreen_hud)
        hud_overlay_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.floating_hud = hud_overlay
        fullscreen_layout.addWidget(
            hud_overlay, 0, 0, Qt.AlignmentFlag.AlignBottom
        )
        self.reveal_hud_button = RevealHudButton(
            "👁️ Tampilkan Kontrol (H)", self.fullscreen_page
        )
        self.reveal_hud_button.clicked.connect(self._show_hud)
        fullscreen_layout.addWidget(
            self.reveal_hud_button,
            0,
            0,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
        )
        self.reveal_hud_button.hide()
        self.hud_toast = QLabel(self.fullscreen_page)
        self.hud_toast.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hud_toast.setStyleSheet(
            "color:#F1F7FF;background:rgba(11,15,25,0.88);"
            "border:1px solid rgba(148,163,184,0.42);border-radius:10px;"
            "padding:8px 12px;font-weight:600;"
        )
        fullscreen_layout.addWidget(
            self.hud_toast,
            0,
            0,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
        )
        self.hud_toast.hide()
        self._hud_toast_timer = QTimer(self)
        self._hud_toast_timer.setSingleShot(True)
        self._hud_toast_timer.setInterval(1200)
        self._hud_toast_timer.timeout.connect(self.hud_toast.hide)
        self.fullscreen_photo.double_clicked.connect(self._toggle_zoom)
        self.views.addWidget(self.fullscreen_page)
        self.page_layout.addWidget(self.views, 1)

        self.gamepad = XboxGamepadWorker(self)
        self.gamepad.connected_changed.connect(self._gamepad_connection_changed)
        self.gamepad.prev_pressed.connect(lambda: self._gamepad_move(-1))
        self.gamepad.next_pressed.connect(lambda: self._gamepad_move(1))
        self.gamepad.select_pressed.connect(self._gamepad_select)
        self.gamepad.delete_pressed.connect(self._gamepad_delete)
        self.gamepad.undo_pressed.connect(self._undo_delete)
        self.gamepad.back_pressed.connect(self._gamepad_back)
        self.gamepad.thumb_click_pressed.connect(self._toggle_fullscreen)

        self._install_shortcuts()
        self._update_action_states()

    def showEvent(self, event):
        super().showEvent(event)
        self.gamepad.start_polling()

    def hideEvent(self, event):
        self.gamepad.stop_polling()
        super().hideEvent(event)

    def _gamepad_connection_changed(self, connected: bool):
        if connected:
            status_text = "🎮 Xbox Controller Terhubung"
            status_style = (
                "color:#6EE7B7;background:#0D2A25;border:1px solid #15803D;"
                "border-radius:10px;padding:6px 10px;font-weight:700;"
            )
        else:
            status_text = "🎮 Gamepad Tidak Terdeteksi"
            status_style = (
                "color:#A8B3C5;background:#202632;border:1px solid #3B4658;"
                "border-radius:10px;padding:6px 10px;font-weight:700;"
            )
        self.gamepad_status.setText(status_text)
        self.gamepad_status.setStyleSheet(status_style)
        self.fullscreen_gamepad_status.setText(status_text)
        self.fullscreen_gamepad_status.setStyleSheet(
            "color:#6EE7B7;font-weight:600;"
            if connected else "color:#A8B3C5;font-weight:600;"
        )

    def _gamepad_move(self, direction: int):
        if self.views.currentIndex() in (1, 2):
            self._navigate(direction)
        else:
            self._move_gallery_highlight(direction)

    def _gamepad_select(self):
        if self.views.currentIndex() == 0 and self._highlighted_path:
            self._show_preview(self._highlighted_path)
        elif self.views.currentIndex() == 2:
            self._toggle_zoom()

    def _gamepad_delete(self):
        if self.views.currentIndex() == 0:
            if self._highlighted_path:
                self._delete_photo(self._highlighted_path, return_to_gallery=True)
        else:
            self._delete_current()

    def _install_shortcuts(self):
        shortcuts = (
            ("Left", lambda: self._navigate(-1)),
            ("Right", lambda: self._navigate(1)),
            ("Delete", self._delete_current),
            ("Ctrl+Z", self._undo_delete),
            ("F11", self._toggle_fullscreen),
            ("F", self._toggle_fullscreen),
            ("Space", self._toggle_zoom),
            ("Esc", self._handle_escape),
            ("H", self._toggle_hud),
        )
        for sequence, callback in shortcuts:
            shortcut = QShortcut(QKeySequence(sequence), self.widget)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)

    def _toggle_fullscreen(self):
        if self._fullscreen_active:
            self._exit_fullscreen()
        elif (
            self.views.currentIndex() == 1
            and self.current_path is not None
            and self.current_path in self.photos
        ):
            self._fullscreen_active = True
            self._set_fullscreen_page_mode(True)
            self._set_hud_hidden(False)
            self._update_fullscreen_info()
            self.views.setCurrentIndex(2)
            self.setFocus(Qt.FocusReason.OtherFocusReason)
            self._update_action_states()
            set_fullscreen = self.context.get("set_manual_fullscreen")
            if set_fullscreen:
                set_fullscreen(True)

    def _exit_fullscreen(self):
        if not self._fullscreen_active:
            return
        self._fullscreen_active = False
        self._set_hud_hidden(False)
        self._set_fullscreen_page_mode(False)
        if self.current_path in self.photos:
            self.views.setCurrentIndex(1)
        else:
            self.views.setCurrentIndex(0)
        self._reset_fullscreen_zoom()
        self._update_action_states()
        set_fullscreen = self.context.get("set_manual_fullscreen")
        if set_fullscreen:
            set_fullscreen(False)

    def _toggle_hud(self):
        if self._fullscreen_active:
            self._set_hud_hidden(not self._hud_hidden)

    def _show_hud(self):
        self._set_hud_hidden(False)

    def _set_hud_hidden(self, hidden: bool):
        self._hud_hidden = hidden
        self.floating_hud.setVisible(not hidden)
        self.reveal_hud_button.setVisible(hidden)

    def _gamepad_back(self):
        if self._fullscreen_active:
            self._toggle_hud()
        else:
            self._show_gallery()

    def _show_hud_toast(self, message: str):
        self.hud_toast.setText(message)
        self.hud_toast.adjustSize()
        self.hud_toast.show()
        self.hud_toast.raise_()
        self._hud_toast_timer.start()

    def _set_fullscreen_page_mode(self, enabled: bool):
        for widget in self._normal_page_widgets:
            widget.setVisible(not enabled)
        if enabled:
            self.page_layout.setContentsMargins(0, 0, 0, 0)
            self.page_layout.setSpacing(0)
            self.setStyleSheet(
                "QWidget#manualSorterPage { background-color:#05070B; }"
            )
        else:
            self.page_layout.setContentsMargins(26, 22, 26, 22)
            self.page_layout.setSpacing(12)
            self.setStyleSheet("")

    def _handle_escape(self):
        if self._fullscreen_active:
            self._exit_fullscreen()
        else:
            self._show_gallery()

    def keyPressEvent(self, event):
        key = event.key()
        modifiers = event.modifiers()
        if key == Qt.Key.Key_Left:
            self._navigate(-1)
        elif key == Qt.Key.Key_Right:
            self._navigate(1)
        elif key == Qt.Key.Key_Delete:
            self._delete_current()
        elif key == Qt.Key.Key_Z and modifiers & Qt.KeyboardModifier.ControlModifier:
            self._undo_delete()
        elif key == Qt.Key.Key_F11 or key == Qt.Key.Key_F:
            self._toggle_fullscreen()
        elif key == Qt.Key.Key_Escape:
            self._handle_escape()
        elif key == Qt.Key.Key_H:
            self._toggle_hud()
        elif key == Qt.Key.Key_Space:
            self._toggle_zoom()
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def _toggle_zoom(self):
        if not self._fullscreen_active or self.fullscreen_photo.source_image is None:
            return
        zoomed = not self.fullscreen_photo.zoomed
        self.fullscreen_scroll.setWidgetResizable(not zoomed)
        self.fullscreen_photo.set_zoomed(zoomed)
        self.fullscreen_zoom_status.setText("100%" if zoomed else "Fit")

    def _reset_fullscreen_zoom(self):
        if self.fullscreen_photo.zoomed:
            self.fullscreen_scroll.setWidgetResizable(True)
            self.fullscreen_photo.set_zoomed(False)
        self.fullscreen_zoom_status.setText("Fit")

    def _update_fullscreen_info(self):
        if self.current_path and self.current_path in self.photos:
            index = self.photos.index(self.current_path) + 1
            self.fullscreen_caption.setText(
                f"{self.current_path.name} • {index} / {len(self.photos)}"
            )
        else:
            self.fullscreen_caption.setText("Tidak ada foto tersisa")

    def activate(self):
        if self.folder:
            return
        suggested = self._suggested_folder()
        if suggested and suggested.is_dir():
            self.set_folder(suggested)

    def _suggested_folder(self) -> Path | None:
        candidates = [
            self.context.get("manual_folder"),
            self.context.get("workspace"),
        ]
        for value in candidates:
            if not value:
                continue
            candidate = Path(value).expanduser()
            if not candidate.is_dir():
                continue
            good_folder = candidate / "01_Bagus"
            if candidate.name != "01_Bagus" and good_folder.is_dir():
                return good_folder.resolve()
            return candidate.resolve()
        return None

    def _choose_folder(self):
        suggested = self._suggested_folder()
        start = str(suggested or Path.home())
        selected = QFileDialog.getExistingDirectory(
            self.widget, "Pilih folder untuk sortir manual", start
        )
        if selected:
            self.set_folder(Path(selected))

    def set_folder(self, folder: Path, remember: bool = True):
        selected = Path(folder).expanduser()
        safe_folder = SecurityGuard.validate_path(selected, selected)
        if not safe_folder.is_dir():
            raise NotADirectoryError(safe_folder)
        database = self.context.get("database")
        saved_manual_folder = (
            database.get_setting("manual_workspace_folder") if database else None
        )
        restore_state = bool(
            saved_manual_folder
            and Path(saved_manual_folder).expanduser().resolve() == safe_folder
        )
        self.folder = safe_folder
        if self.context.get("manual_folder") != safe_folder:
            if restore_state:
                self.undo_stack = self._load_saved_undo_stack(safe_folder)
            else:
                self.undo_stack.clear()
        if restore_state and database:
            try:
                self._pending_restore_index = max(
                    0, int(database.get_setting("last_manual_sort_index", "0"))
                )
            except (TypeError, ValueError):
                self._pending_restore_index = 0
        else:
            self._pending_restore_index = None
        self.undo_button.setEnabled(bool(self.undo_stack))
        self.context["manual_folder"] = safe_folder
        self.context["workspace"] = safe_folder
        if remember:
            remember_workspace = self.context.get("remember_workspace")
            if remember_workspace:
                remember_workspace(safe_folder, "manual")
        self.folder_label.setText(str(safe_folder))
        self._refresh_folder()

    def _load_saved_undo_stack(self, folder: Path) -> list[tuple[Path, Path]]:
        database = self.context.get("database")
        if not database:
            return []
        stored = database.get_setting("manual_undo_stack_json", "[]")
        try:
            entries = json.loads(stored or "[]")
        except json.JSONDecodeError:
            return []
        if not isinstance(entries, list):
            return []
        restored = []
        for pair in entries:
            if not isinstance(pair, list) or len(pair) != 2:
                continue
            try:
                original = SecurityGuard.validate_path(Path(pair[0]), folder)
                deleted = SecurityGuard.validate_path(Path(pair[1]), folder)
            except (TypeError, ValueError, PermissionError, FileNotFoundError):
                continue
            if (
                SecurityGuard.is_safe_path(original, folder)
                and SecurityGuard.is_safe_path(deleted, folder)
                and deleted.is_file()
            ):
                restored.append((original, deleted))
        return restored

    def save_session_state(self):
        if not self.folder:
            return
        database = self.context.get("database")
        if not database:
            return
        index = (
            self.photos.index(self.current_path)
            if self.current_path in self.photos else 0
        )
        database.set_settings({
            "manual_workspace_folder": str(self.folder),
            "last_manual_sort_index": str(index),
            "manual_undo_stack_json": json.dumps(
                [[str(original), str(deleted)] for original, deleted in self.undo_stack]
            ),
        })

    def _refresh_folder(self, preferred_path: Path | None = None):
        if not self.folder:
            return
        root = self.folder
        self._preferred_path = preferred_path
        self._set_busy(True)
        self.status.setText("Memuat foto dan thumbnail…")

        def scan():
            photos = []
            skipped = 0
            deleted = 0
            for path in root.rglob("*"):
                if not SecurityGuard.is_safe_path(path, root):
                    continue
                safe_path = SecurityGuard.validate_path(path, root)
                relative_parts = safe_path.relative_to(root).parts
                if "_delete" in relative_parts:
                    if safe_path.is_file() and safe_path.suffix.lower() in IMAGE_SUFFIXES:
                        deleted += 1
                    continue
                if not safe_path.is_file() or safe_path.suffix.lower() not in IMAGE_SUFFIXES:
                    continue
                try:
                    raw = SecurityGuard.read_image_bytes(safe_path, root)
                    thumbnail = cv2.imdecode(
                        np.frombuffer(raw, np.uint8), cv2.IMREAD_REDUCED_COLOR_8
                    )
                    if thumbnail is None:
                        skipped += 1
                        continue
                    height, width = thumbnail.shape[:2]
                    scale = min(1.0, 320 / max(height, width))
                    if scale < 1:
                        thumbnail = cv2.resize(
                            thumbnail, None, fx=scale, fy=scale,
                            interpolation=cv2.INTER_AREA,
                        )
                    photos.append((safe_path, image_to_qimage(thumbnail)))
                except (OSError, ValueError, PermissionError):
                    skipped += 1
            photos.sort(key=lambda item: str(item[0]).casefold())
            return photos, deleted, skipped

        start_worker(
            self.widget, scan,
            on_result=self._gallery_loaded,
            on_finished=lambda: self._set_busy(False),
        )

    def _gallery_loaded(self, result):
        photos, deleted, skipped = result
        self.photos = [path for path, _image in photos]
        self.thumbnails = {path: image for path, image in photos}
        self.delete_count = deleted
        self.remaining_label.setText(f"{len(self.photos)} foto tersisa")
        self.deleted_label.setText(f"{self.delete_count} foto di _delete")
        self._render_gallery()
        self.status.setText(
            f"{len(self.photos)} foto siap ditinjau · {skipped} file tidak dapat dibuka."
        )
        preferred = self._preferred_path
        self._preferred_path = None
        restore_index = self._pending_restore_index
        self._pending_restore_index = None
        if preferred and preferred in self.photos:
            self._show_preview(preferred)
        elif restore_index is not None and self.photos:
            index = min(restore_index, len(self.photos) - 1)
            self._show_preview(self.photos[index])
        else:
            self.views.setCurrentIndex(0)
        self.save_session_state()

    def _render_gallery(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._gallery_tiles.clear()
        if self._highlighted_path not in self.photos:
            self._highlighted_path = self.photos[0] if self.photos else None
        for index, path in enumerate(self.photos):
            tile = HoverCard()
            tile_layout = QVBoxLayout(tile)
            tile_layout.setContentsMargins(8, 8, 8, 8)
            button = QToolButton()
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setText(path.name)
            button.setToolTip(str(path))
            button.setIcon(QIcon(QPixmap.fromImage(self.thumbnails[path])))
            button.setIconSize(QSize(190, 132))
            button.setMinimumSize(210, 170)
            button.clicked.connect(
                lambda checked=False, selected=path: self._show_preview(selected)
            )
            tile_layout.addWidget(button)
            self.grid.addWidget(tile, index // 4, index % 4)
            self._gallery_tiles[path] = tile
        self._update_gallery_highlight()

    def _set_gallery_highlight(self, path: Path | None):
        self._highlighted_path = path if path in self.photos else None
        self._update_gallery_highlight()

    def _update_gallery_highlight(self):
        for path, tile in self._gallery_tiles.items():
            if path == self._highlighted_path:
                tile.setStyleSheet("QFrame#glassCard { border:2px solid #38BDF8; }")
            else:
                tile.setStyleSheet("")

    def _move_gallery_highlight(self, direction: int):
        if not self.photos:
            return
        if self._highlighted_path not in self.photos:
            index = 0 if direction >= 0 else len(self.photos) - 1
        else:
            index = self.photos.index(self._highlighted_path)
            index = max(0, min(len(self.photos) - 1, index + direction))
        self._set_gallery_highlight(self.photos[index])

    def _show_preview(self, path: Path):
        if path not in self.photos or not self.folder:
            return
        self._set_gallery_highlight(path)
        self.current_path = path
        self.save_session_state()
        self.views.setCurrentIndex(2 if self._fullscreen_active else 1)
        self.preview_caption.setText(f"{path.name}  ·  {self.photos.index(path) + 1} / {len(self.photos)}")
        self.preview_label.setText("Memuat foto resolusi penuh…")
        if self._fullscreen_active:
            self._reset_fullscreen_zoom()
        self.fullscreen_photo.clear_image("Memuat foto resolusi penuh…")
        self._update_fullscreen_info()
        if self._preview_busy:
            self._preview_pending = path
            return
        self._start_preview(path)

    def _start_preview(self, path: Path):
        if not self.folder:
            return
        root = self.folder
        self._preview_busy = True
        self.delete_button.setEnabled(False)
        self.fullscreen_delete_button.setEnabled(False)

        def load():
            raw = SecurityGuard.read_image_bytes(path, root)
            image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                raise ValueError(f"Tidak dapat membuka foto: {path.name}")
            return image_to_qimage(image)

        start_worker(
            self.widget, load,
            on_result=lambda image: self._preview_loaded(path, image),
            on_finished=lambda: self._preview_finished(path),
        )

    def _preview_loaded(self, path: Path, image):
        if self.current_path == path:
            self.preview_label.set_image(image)
            self.fullscreen_photo.set_image(image)

    def _preview_finished(self, path: Path):
        self._preview_busy = False
        pending = self._preview_pending
        self._preview_pending = None
        if pending and pending != path and pending == self.current_path:
            self._start_preview(pending)
        else:
            self._update_action_states()

    def _navigate(self, direction: int):
        if self.views.currentIndex() not in (1, 2) or not self.current_path or not self.photos:
            return
        index = self.photos.index(self.current_path)
        next_index = max(0, min(len(self.photos) - 1, index + direction))
        if next_index != index:
            self._show_preview(self.photos[next_index])

    def _show_gallery(self):
        if self._fullscreen_active:
            self._exit_fullscreen()
        if self.views.currentIndex() == 1:
            if self.current_path in self.photos:
                self._set_gallery_highlight(self.current_path)
            self.views.setCurrentIndex(0)

    def _delete_current(self):
        if not self.current_path:
            return
        self._delete_photo(self.current_path)

    def _delete_photo(self, original: Path, return_to_gallery: bool = False):
        if self._busy or not self.folder:
            return
        if original not in self.photos:
            return
        root = self.folder
        self._delete_to_gallery = return_to_gallery
        index = self.photos.index(original)
        next_path = self.photos[index + 1] if index + 1 < len(self.photos) else (
            self.photos[index - 1] if index > 0 else None
        )
        self._set_busy(True)
        self.status.setText(f"Memindahkan {original.name} ke _delete…")

        def move_to_delete():
            if not SecurityGuard.is_safe_path(original, root):
                raise PermissionError("Foto berada di luar folder kerja.")
            safe_source = SecurityGuard.validate_image(original, root)
            relative = safe_source.relative_to(root)
            delete_root = SecurityGuard.validate_path(root / "_delete", root)
            destination = SecurityGuard.validate_path(delete_root / relative, root)
            if not SecurityGuard.is_safe_path(destination, root):
                raise PermissionError("Tujuan _delete berada di luar folder kerja.")
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                raise FileExistsError(f"File tujuan sudah ada: {destination}")
            shutil.move(str(safe_source), str(destination))
            return safe_source, destination, next_path

        start_worker(
            self.widget, move_to_delete,
            on_result=self._delete_completed,
            on_finished=lambda: self._set_busy(False),
        )

    def _delete_completed(self, result):
        original, deleted_path, next_path = result
        self.undo_stack.append((original, deleted_path))
        self.undo_button.setEnabled(True)
        self.delete_count += 1
        self.photos = [path for path in self.photos if path != original]
        self.thumbnails.pop(original, None)
        self.remaining_label.setText(f"{len(self.photos)} foto tersisa")
        self.deleted_label.setText(f"{self.delete_count} foto di _delete")
        self._render_gallery()
        self.status.setText(f"{original.name} dipindahkan ke _delete · dapat di-undo.")
        if self._fullscreen_active and self._hud_hidden:
            self._show_hud_toast("🗑️ Dipindah ke _delete")
        if self._delete_to_gallery:
            self._delete_to_gallery = False
            self.current_path = next_path if next_path in self.photos else None
            if self.current_path:
                self._set_gallery_highlight(self.current_path)
            self.views.setCurrentIndex(0)
        elif next_path and next_path in self.photos:
            self._show_preview(next_path)
        else:
            self._delete_to_gallery = False
            self.current_path = None
            self.preview_label.source_image = None
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText("Tidak ada foto tersisa di folder ini.")
            if self._fullscreen_active:
                self._reset_fullscreen_zoom()
                self.fullscreen_photo.clear_image("Tidak ada foto tersisa di folder ini.")
                self._update_fullscreen_info()
                self.views.setCurrentIndex(2)
            else:
                self.fullscreen_photo.clear_image("Pilih foto dari galeri untuk melihat pratinjau.")
                self.views.setCurrentIndex(0)
        self.save_session_state()

    def _undo_delete(self):
        if self._busy or not self.folder or not self.undo_stack:
            return
        original, deleted_path = self.undo_stack[-1]
        root = self.folder
        self._set_busy(True)
        self.status.setText(f"Memulihkan {original.name}…")

        def restore():
            if not SecurityGuard.is_safe_path(deleted_path, root):
                raise PermissionError("File di _delete berada di luar folder kerja.")
            if not SecurityGuard.is_safe_path(original, root):
                raise PermissionError("Lokasi pemulihan berada di luar folder kerja.")
            safe_deleted = SecurityGuard.validate_image(deleted_path, root)
            safe_original = SecurityGuard.validate_path(original, root)
            if safe_original.exists():
                raise FileExistsError(f"Lokasi asal sudah digunakan: {safe_original}")
            safe_original.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(safe_deleted), str(safe_original))
            return safe_original

        start_worker(
            self.widget, restore,
            on_result=self._undo_completed,
            on_finished=lambda: self._undo_finished(original),
        )

    def _undo_completed(self, restored: Path):
        if self.undo_stack and self.undo_stack[-1][0] == restored:
            self.undo_stack.pop()
        self.undo_button.setEnabled(bool(self.undo_stack))
        self.save_session_state()
        self.status.setText(f"{restored.name} dipulihkan ke folder asal.")
        if self._fullscreen_active and self._hud_hidden:
            self._show_hud_toast("↩ Foto dikembalikan")
        self._restored_path = restored

    def _undo_finished(self, original: Path):
        self._set_busy(False)
        if getattr(self, "_restored_path", None) == original:
            self._restored_path = None
            self._refresh_folder(preferred_path=original)

    def _set_busy(self, busy: bool):
        self._busy = busy
        self.choose_button.setEnabled(not busy)
        self._update_action_states()

    def _update_action_states(self):
        has_current = self.current_path in self.photos
        is_preview = self.views.currentIndex() == 1
        is_fullscreen = self.views.currentIndex() == 2
        can_navigate = not self._busy and has_current
        self.previous_button.setEnabled(not self._busy)
        self.next_button.setEnabled(not self._busy)
        self.delete_button.setEnabled(
            not self._busy and not self._preview_busy and is_preview and has_current
        )
        self.fullscreen_button.setEnabled(
            not self._busy and not self._preview_busy and is_preview and has_current
        )
        self.undo_button.setEnabled(not self._busy and bool(self.undo_stack))
        self.fullscreen_previous_button.setEnabled(can_navigate and is_fullscreen)
        self.fullscreen_next_button.setEnabled(can_navigate and is_fullscreen)
        self.fullscreen_delete_button.setEnabled(
            not self._busy and not self._preview_busy and is_fullscreen and has_current
        )
        self.fullscreen_undo_button.setEnabled(
            not self._busy and bool(self.undo_stack) and is_fullscreen
        )
