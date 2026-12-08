"""Lightweight native XInput polling for Xbox controllers on Windows."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

from PySide6.QtCore import QObject, QTimer, Signal


class _XInputGamepad(ctypes.Structure):
    _fields_ = [
        ("wButtons", wintypes.WORD),
        ("bLeftTrigger", ctypes.c_ubyte),
        ("bRightTrigger", ctypes.c_ubyte),
        ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


class _XInputState(ctypes.Structure):
    _fields_ = [("dwPacketNumber", wintypes.DWORD), ("Gamepad", _XInputGamepad)]


class XboxGamepadWorker(QObject):
    connected_changed = Signal(bool)
    prev_pressed = Signal()
    next_pressed = Signal()
    select_pressed = Signal()
    delete_pressed = Signal()
    undo_pressed = Signal()
    back_pressed = Signal()
    thumb_click_pressed = Signal()

    _BUTTONS = {
        "dpad_left": 0x0004,
        "dpad_right": 0x0008,
        "back": 0x0020,
        "start": 0x0010,
        "left_thumb": 0x0040,
        "right_thumb": 0x0080,
        "lb": 0x0100,
        "rb": 0x0200,
        "a": 0x1000,
        "b": 0x2000,
        "x": 0x4000,
        "y": 0x8000,
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._xinput_library, self._get_state = self._load_xinput()
        self._connected = False
        self._previous_buttons = 0
        self._direction = 0
        self._next_repeat_at = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(35)
        self._timer.timeout.connect(self._poll)

    @staticmethod
    def _load_xinput() -> tuple[object | None, object | None]:
        win_dll = getattr(ctypes, "WinDLL", None)
        if win_dll is None:
            return None, None
        for dll_name in ("xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll"):
            try:
                library = win_dll(dll_name)
                get_state = library.XInputGetState
            except OSError:
                continue
            except AttributeError:
                continue
            get_state.argtypes = [wintypes.DWORD, ctypes.POINTER(_XInputState)]
            get_state.restype = wintypes.DWORD
            return library, get_state
        return None, None

    def start_polling(self):
        if self._get_state is not None and not self._timer.isActive():
            self._poll()
            self._timer.start()

    def stop_polling(self):
        self._timer.stop()
        self._reset_input_state()

    def _poll(self):
        if self._get_state is None:
            return
        state = _XInputState()
        if self._get_state(0, ctypes.byref(state)) != 0:
            self._set_connected(False)
            self._reset_input_state()
            return

        self._set_connected(True)
        self._process_input(
            state.Gamepad.wButtons,
            state.Gamepad.sThumbLX,
            time.monotonic(),
        )

    def _set_connected(self, connected: bool):
        if self._connected != connected:
            self._connected = connected
            self.connected_changed.emit(connected)

    def _reset_input_state(self):
        self._previous_buttons = 0
        self._direction = 0
        self._next_repeat_at = 0.0

    def _process_input(self, buttons: int, thumb_x: int, now: float):
        rising = buttons & ~self._previous_buttons
        self._previous_buttons = buttons

        if rising & self._BUTTONS["a"]:
            self.select_pressed.emit()
        if rising & (self._BUTTONS["x"] | self._BUTTONS["b"]):
            self.delete_pressed.emit()
        if rising & self._BUTTONS["y"]:
            self.undo_pressed.emit()
        if rising & (self._BUTTONS["back"] | self._BUTTONS["start"]):
            self.back_pressed.emit()
        if rising & (
            self._BUTTONS["left_thumb"] | self._BUTTONS["right_thumb"]
        ):
            self.thumb_click_pressed.emit()

        left = bool(
            buttons & (self._BUTTONS["dpad_left"] | self._BUTTONS["lb"])
        ) or thumb_x < -16000
        right = bool(
            buttons & (self._BUTTONS["dpad_right"] | self._BUTTONS["rb"])
        ) or thumb_x > 16000
        direction = -1 if left and not right else 1 if right and not left else 0

        if direction == 0:
            self._direction = 0
            return
        if direction != self._direction:
            self._direction = direction
            self._next_repeat_at = now + 0.4
            self._emit_direction(direction)
        elif now >= self._next_repeat_at:
            self._emit_direction(direction)
            self._next_repeat_at = now + 0.15

    def _emit_direction(self, direction: int):
        if direction < 0:
            self.prev_pressed.emit()
        else:
            self.next_pressed.emit()
