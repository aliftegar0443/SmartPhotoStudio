"""Shared Qt widgets, styling and background-worker primitives."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import (
    QObject, QThread, Signal, Slot, Qt, QPropertyAnimation, QEasingCurve,
)
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from core.security_guard import SecurityGuard

class Worker(QObject):
    progress = Signal(int, str)
    result = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, function, *args, pass_progress=False, **kwargs):
        super().__init__()
        self.function, self.args, self.kwargs = function, args, kwargs
        self.pass_progress = pass_progress

    def run(self):
        try:
            if self.pass_progress:
                self.kwargs["progress"] = self.progress
            self.result.emit(self.function(*self.args, **self.kwargs))
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.finished.emit()


class CallbackRelay(QObject):
    """Deliver arbitrary page callbacks through a QObject in the UI thread."""

    def __init__(self, callback, parent=None):
        super().__init__(parent)
        self.callback = callback

    @Slot(object)
    def dispatch(self, value):
        try:
            self.callback(value)
        finally:
            self.deleteLater()

    @Slot(str)
    def dispatch_error(self, message):
        try:
            self.callback(message)
        finally:
            self.deleteLater()

    @Slot(int, str)
    def dispatch_progress(self, value: int, message: str):
        self.callback(value, message)

    @Slot()
    def dispatch_finished(self):
        try:
            self.callback()
        finally:
            self.deleteLater()


def start_worker(owner: QWidget, function, *args, on_result=None, on_progress=None,
                 on_finished=None, pass_progress=False):
    """Keep thread/worker references alive for the lifetime of the operation."""
    thread = QThread(owner)
    worker = Worker(function, *args, pass_progress=pass_progress)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    if on_result:
        result_relay = CallbackRelay(on_result, owner)
        worker.result.connect(result_relay.dispatch, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(result_relay.deleteLater, Qt.ConnectionType.QueuedConnection)
    if on_progress:
        progress_relay = CallbackRelay(on_progress, owner)
        worker.progress.connect(progress_relay.dispatch_progress, Qt.ConnectionType.QueuedConnection)
        thread.finished.connect(progress_relay.deleteLater)
    if on_finished:
        finished_relay = CallbackRelay(on_finished, owner)
        thread.finished.connect(finished_relay.dispatch_finished, Qt.ConnectionType.QueuedConnection)
    error_relay = CallbackRelay(
        lambda message: QMessageBox.critical(owner, "Operasi gagal", message), owner
    )
    worker.failed.connect(error_relay.dispatch_error, Qt.ConnectionType.QueuedConnection)
    worker.finished.connect(thread.quit)
    worker.finished.connect(worker.deleteLater)
    owner._workers = getattr(owner, "_workers", [])
    owner._workers.append((thread, worker))

    cleanup_relay = CallbackRelay(
        lambda: owner._workers.__setitem__(
            slice(None), [entry for entry in owner._workers if entry[0] is not thread]
        ),
        owner,
    )
    thread.finished.connect(cleanup_relay.dispatch_finished, Qt.ConnectionType.QueuedConnection)
    thread.finished.connect(thread.deleteLater)
    thread.start()
    return thread


def card(title: str, description: str = "") -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    heading = QLabel(title)
    heading.setStyleSheet("font-size: 17px; font-weight: 600;")
    layout.addWidget(heading)
    if description:
        layout.addWidget(QLabel(description))
    return frame, layout


class HoverCard(QFrame):
    """Card with a restrained animated cyan glow on hover."""

    def __init__(self, object_name: str = "glassCard", parent=None):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.shadow = QGraphicsDropShadowEffect(self)
        self.shadow.setBlurRadius(7)
        self.shadow.setOffset(0, 0)
        self.shadow.setColor(Qt.GlobalColor.transparent)
        self.setGraphicsEffect(self.shadow)
        self.glow = QPropertyAnimation(self.shadow, b"blurRadius", self)
        self.glow.setDuration(180)
        self.glow.setEasingCurve(QEasingCurve.Type.OutCubic)

    def enterEvent(self, event):
        self.glow.stop()
        self.glow.setStartValue(self.shadow.blurRadius())
        self.glow.setEndValue(22)
        self.glow.start()
        self.shadow.setColor(Qt.GlobalColor.cyan)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.glow.stop()
        self.glow.setStartValue(self.shadow.blurRadius())
        self.glow.setEndValue(7)
        self.glow.start()
        self.shadow.setColor(Qt.GlobalColor.transparent)
        super().leaveEvent(event)


def choose_folder(parent: QWidget, title: str = "Pilih folder") -> Path | None:
    selected = QFileDialog.getExistingDirectory(parent, title, str(Path.home()))
    return Path(selected).resolve() if selected else None


def choose_images(parent: QWidget, workspace: Path) -> list[Path]:
    selected, _ = QFileDialog.getOpenFileNames(
        parent, "Pilih foto", str(workspace), "Gambar (*.jpg *.jpeg *.png *.webp *.heic *.heif)"
    )
    return [SecurityGuard.validate_path(path, workspace) for path in selected]


def image_to_qimage(image) -> QImage:
    """Convert OpenCV BGR pixels to a detached Qt image."""
    import cv2
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    height, width, channels = rgb.shape
    return QImage(rgb.data, width, height, channels * width, QImage.Format.Format_RGB888).copy()


def page_header(title: str, description: str = "") -> tuple[QWidget, QVBoxLayout]:
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(26, 22, 26, 22)
    title_label = QLabel(title)
    title_label.setStyleSheet("font-size: 26px; font-weight: 700;")
    layout.addWidget(title_label)
    if description:
        layout.addWidget(QLabel(description))
    return widget, layout
