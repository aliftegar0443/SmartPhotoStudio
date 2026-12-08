"""Application entry point for Smart Photo Studio."""

from __future__ import annotations

import ctypes
import gc
import sqlite3
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMainWindow, QPushButton, QStackedWidget,
    QMessageBox, QSizePolicy, QVBoxLayout, QWidget,
)

from core.database import StudioDatabase
from core.icon_generator import ensure_app_icons
from core.path_helper import resource_path
from ui.theme import CYBER_THEME
from ui.duplicate_page import DuplicatePage
from ui.export_page import ExportPage
from ui.home_page import HomePage
from ui.manual_sorter_page import ManualSorterPage
from ui.sorter_page import SorterPage
from ui.studio_page import StudioPage
from ui.system_page import SystemPage


APP_ICON_PATH = Path(resource_path("assets/app_icon.png"))


def _set_windows_app_user_model_id():
    if sys.platform != "win32":
        return
    set_app_id = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
    set_app_id.argtypes = [ctypes.c_wchar_p]
    set_app_id.restype = ctypes.c_long
    result = set_app_id("SmartPhotoStudio.DesktopApp.1")
    if result < 0:
        raise OSError(f"Could not set Windows AppUserModelID (HRESULT {result:#x})")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Smart Photo Studio")
        self.setWindowIcon(QIcon(str(APP_ICON_PATH)))
        self.resize(1440, 900)
        self._close_waiting_thread_ids: set[int] = set()
        self._immersive_fullscreen = False
        self._restore_was_maximized = False
        self._restore_was_fullscreen = False
        engine_status = self._engine_status()
        self.database = StudioDatabase()
        try:
            last_active_page = int(self.database.get_setting("last_active_page", "0"))
        except (TypeError, ValueError):
            last_active_page = 0
        self._last_active_page = min(max(last_active_page, 0), 6)
        saved_workspace = self.database.get_setting("last_workspace_folder")
        workspace = Path(saved_workspace) if saved_workspace and Path(saved_workspace).is_dir() else None
        try:
            blur_threshold = float(self.database.get_setting("sorter_sensitivity", "85"))
        except (TypeError, ValueError):
            blur_threshold = 85.0
        self.context = {
            "workspace": workspace,
            "blur_threshold": blur_threshold,
            "database": self.database,
        }
        self.context["set_manual_fullscreen"] = self.set_manual_fullscreen
        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        sidebar = QWidget()
        self.sidebar = sidebar
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(220)
        side_layout = QVBoxLayout(sidebar)
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(6, 10, 6, 10)
        brand_row.setSpacing(8)
        brand_icon = QLabel()
        brand_icon.setFixedSize(36, 36)
        brand_icon.setPixmap(QPixmap(str(APP_ICON_PATH)).scaled(
            36, 36,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ))
        brand_icon.setToolTip("Smart Photo Studio")
        brand = QLabel("SMART\nPHOTO STUDIO")
        brand.setStyleSheet("font-size:15px;font-weight:800;color:#67D8FA;")
        brand_row.addWidget(brand_icon)
        brand_row.addWidget(brand)
        brand_row.addStretch(1)
        side_layout.addLayout(brand_row)
        side_layout.addWidget(QLabel("RUANG KERJA OFFLINE"))
        self.stack = QStackedWidget()
        self.stack.setMinimumSize(0, 0)
        self.stack.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.pages = [
            HomePage(self.context), SorterPage(self.context),
            ManualSorterPage(self.context), StudioPage(self.context),
            DuplicatePage(self.context), ExportPage(self.context), SystemPage(self.context),
        ]
        for page in self.pages:
            self.stack.addWidget(page.widget)
        self.context["show_page"] = self.stack.setCurrentIndex
        self.context["remember_workspace"] = self._remember_workspace
        self.context["remember_folder"] = self._remember_workspace
        self.context["clear_memory_cache"] = self._clear_memory_caches
        self.context["open_manual_sorter"] = self._open_manual_sorter
        self.pages[0].signals.navigate.connect(self.stack.setCurrentIndex)
        self.pages[0].signals.open_folder.connect(self._open_recent_folder)
        self.pages[1].scan_completed.connect(self._scan_completed)
        self.stack.currentChanged.connect(self._page_changed)
        self.nav_buttons = []
        for index, title in enumerate(
            (
                "Beranda", "Penyortir Foto", "Sortir Manual", "Darkroom Studio",
                "Bersihkan Duplikat", "Export & Watermark", "Monitor Perangkat",
            )
        ):
            button = QPushButton(title)
            button.setObjectName("navButton")
            button.clicked.connect(lambda checked=False, i=index: self.stack.setCurrentIndex(i))
            side_layout.addWidget(button)
            self.nav_buttons.append(button)
        side_layout.addStretch(1)
        content = QVBoxLayout()
        content.setContentsMargins(0, 0, 0, 0)
        topbar = QWidget()
        self.topbar = topbar
        topbar.setObjectName("topbar")
        topbar_layout = QHBoxLayout(topbar)
        topbar_layout.setContentsMargins(20, 8, 20, 8)
        topbar_layout.addWidget(QLabel("STUDIO  /  FOLDER KERJA LOKAL"))
        topbar_layout.addStretch(1)
        self.ai_status = QLabel(engine_status)
        self.security_status = QLabel("◈  SecurityGuard: AKTIF")
        self.security_status.setStyleSheet("color:#6EE7B7;font-weight:700;")
        topbar_layout.addWidget(self.ai_status)
        topbar_layout.addSpacing(18)
        topbar_layout.addWidget(self.security_status)
        content.addWidget(topbar)
        content.addWidget(self.stack, 1)
        layout.addWidget(sidebar)
        layout.addLayout(content, 1)
        self.setCentralWidget(root)
        self.setStyleSheet(CYBER_THEME)
        self._restore_sessions()
        self.context["workspace"] = workspace
        if self._last_active_page == self.stack.currentIndex():
            self._page_changed(self._last_active_page)
        else:
            self.stack.setCurrentIndex(self._last_active_page)

    def _remember_workspace(self, folder: Path, page_key: str = "workspace"):
        safe_folder = Path(folder).expanduser().resolve(strict=True)
        if not safe_folder.is_dir():
            raise NotADirectoryError(safe_folder)
        self.context["workspace"] = safe_folder
        settings = {"last_workspace_folder": str(safe_folder)}
        if page_key:
            settings[f"{page_key}_workspace_folder"] = str(safe_folder)
        self.database.set_settings(settings)
        self.database.record_folder(safe_folder)
        self.pages[0]._remember_folder(safe_folder)
        self.pages[0].folder_label.setText(str(safe_folder))

    def _restore_sessions(self):
        global_folder = self.context.get("workspace")

        def saved_folder(page_key: str):
            value = self.database.get_setting(f"{page_key}_workspace_folder")
            folder = Path(value).expanduser() if value else None
            return folder.resolve(strict=True) if folder and folder.is_dir() else None

        category_names = ("01_Bagus", "02_Bisa_Diselamatkan", "03_Rusak_Parah")

        def has_sorted_categories(folder: Path | None) -> bool:
            return bool(
                folder and all(
                    (folder / category).is_dir() for category in category_names
                )
            )

        sorter_folder = (
            global_folder if has_sorted_categories(global_folder) else saved_folder("sorter")
        )
        if has_sorted_categories(sorter_folder):
            self.pages[1].restore_folder(sorter_folder)

        manual_folder = saved_folder("manual")
        if manual_folder is None and self._last_active_page == 2:
            manual_folder = global_folder
        if manual_folder:
            self.pages[2].set_folder(manual_folder, remember=False)

        studio_folder = saved_folder("studio")
        if studio_folder is None and self._last_active_page == 3:
            studio_folder = global_folder
        self.pages[3].restore_session(studio_folder)

        export_folder = saved_folder("export")
        if export_folder is None and self._last_active_page == 5:
            export_folder = global_folder
        if export_folder:
            self.pages[5].restore_folder(export_folder)

    def set_manual_fullscreen(self, enabled: bool):
        if enabled == self._immersive_fullscreen:
            return
        if enabled:
            self._restore_was_fullscreen = self.isFullScreen()
            self._restore_was_maximized = self.isMaximized()
            self._immersive_fullscreen = True
            self.sidebar.hide()
            self.topbar.hide()
            self.showFullScreen()
            return

        self._immersive_fullscreen = False
        self.sidebar.show()
        self.topbar.show()
        if self._restore_was_fullscreen:
            self.showFullScreen()
        elif self._restore_was_maximized:
            self.showMaximized()
        else:
            self.showNormal()

    def _page_changed(self, index: int):
        self.database.set_setting("last_active_page", str(index))
        for button_index, button in enumerate(self.nav_buttons):
            button.setProperty("active", button_index == index)
            button.style().unpolish(button)
            button.style().polish(button)
        if index == 2:
            self.pages[2].activate()
            if self.pages[2].folder:
                self.context["workspace"] = self.pages[2].folder
        elif index == 3:
            self.pages[3].activate()
            selected = self.context.get("selected_image")
            if selected:
                self.pages[3].load_selected(Path(selected))
            self.pages[3].refresh_preview()
        elif index == 1 and self.pages[1].folder:
            self.context["workspace"] = self.pages[1].folder
        elif index == 5 and self.pages[5].source:
            self.context["workspace"] = self.pages[5].source

    @staticmethod
    def _engine_status():
        try:
            import onnxruntime as ort
            providers = ort.get_available_providers()
            if "DmlExecutionProvider" in providers:
                return "◉  Mesin AI: GPU AKTIF · DirectML"
            return "◉  Mesin AI: CPU AKTIF"
        except ImportError:
            return "◉  Mesin AI: OpenCV CPU AKTIF"

    def _open_recent_folder(self, folder: str):
        self.pages[1].set_folder(Path(folder))
        self.stack.setCurrentIndex(1)

    def _open_manual_sorter(self, folder: Path):
        self.pages[2].set_folder(Path(folder))
        self.stack.setCurrentIndex(2)

    def _scan_completed(self, total: int, rescued: int, severe: int):
        self.pages[0].record_scan(total, rescued, severe)

    def _clear_memory_caches(self) -> tuple[int, int]:
        cleared_items = 0
        for page in self.pages:
            clear_cache = getattr(page, "clear_memory_cache", None)
            if clear_cache:
                cleared_items += clear_cache()
        return cleared_items, gc.collect()

    def closeEvent(self, event):
        active_threads = []
        for page in self.pages:
            owner = page.widget
            for thread, _worker in getattr(owner, "_workers", []):
                try:
                    if thread.isRunning():
                        active_threads.append(thread)
                except RuntimeError:
                    continue
            ai_thread = getattr(page, "_ai_thread", None)
            if ai_thread is not None:
                try:
                    if ai_thread.isRunning():
                        active_threads.append(ai_thread)
                except RuntimeError:
                    continue
        if active_threads:
            event.ignore()
            for thread in active_threads:
                thread_id = id(thread)
                if thread_id in self._close_waiting_thread_ids:
                    continue
                self._close_waiting_thread_ids.add(thread_id)
                thread.finished.connect(
                    lambda identifier=thread_id: self._retry_close(identifier),
                    Qt.ConnectionType.QueuedConnection,
                )
            return
        try:
            settings = {
                "last_active_page": str(self.stack.currentIndex()),
                "sorter_sensitivity": str(self.pages[0].sensitivity.value()),
            }
            workspace = self.context.get("workspace")
            if workspace and Path(workspace).is_dir():
                settings["last_workspace_folder"] = str(Path(workspace))
            self.database.set_settings(settings)
            self.pages[2].save_session_state()
            self.pages[3].save_session_state()
        except (OSError, sqlite3.Error, ValueError) as exc:
            QMessageBox.critical(self, "Gagal menyimpan sesi", str(exc))
            event.ignore()
            return
        super().closeEvent(event)

    def _retry_close(self, thread_id: int):
        self._close_waiting_thread_ids.discard(thread_id)
        self.close()


def main() -> int:
    ensure_app_icons(APP_ICON_PATH.parent)
    _set_windows_app_user_model_id()
    app = QApplication(sys.argv)
    app.setApplicationName("Smart Photo Studio")
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(str(APP_ICON_PATH)))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
