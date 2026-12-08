"""System and hardware monitor page with visible-only usage polling."""

from __future__ import annotations

import gc

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QGridLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from core.system_monitor import HardwareInfo, SystemMonitor
from .common import HoverCard, start_worker


def _gigabytes(value: int) -> str:
    return f"{value / (1024 ** 3):.1f} GB"


class SystemPage(QWidget):
    def __init__(self, context: dict, parent=None):
        super().__init__(parent)
        self.context = context
        self.widget = self
        self.monitor = SystemMonitor()
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(26, 22, 26, 22)
        main_layout.setSpacing(14)

        title = QLabel("Monitor Perangkat")
        title.setObjectName("pageTitle")
        subtitle = QLabel("Pantau beban CPU, memori, kartu grafis, dan backend AI.")
        subtitle.setStyleSheet("color:#8C9AAF;")
        main_layout.addWidget(title)
        main_layout.addWidget(subtitle)

        cards = QGridLayout()
        cards.setSpacing(14)
        self.cpu_card, cpu_layout = self._make_card("PROSESOR  /  CPU")
        self.ram_card, ram_layout = self._make_card("MEMORI  /  RAM")
        self.gpu_card, gpu_layout = self._make_card("KARTU GRAFIS  /  AKSELERASI AI")
        cards.addWidget(self.cpu_card, 0, 0)
        cards.addWidget(self.ram_card, 0, 1)
        cards.addWidget(self.gpu_card, 0, 2)
        self.cpu_name = self._add_value(cpu_layout, "Mendeteksi prosesor…", True)
        self.cpu_cores = self._add_value(cpu_layout, "Core / Thread: —")
        cpu_layout.addWidget(QLabel("Beban CPU sistem"))
        self.cpu_progress = QProgressBar()
        self.cpu_progress.setRange(0, 100)
        self.cpu_progress.setFormat("%p%")
        cpu_layout.addWidget(self.cpu_progress)
        self.cpu_usage = self._add_value(cpu_layout, "CPU sistem: 0.0%")
        self.process_cpu = self._add_value(cpu_layout, "CPU aplikasi ini: 0.0%")

        self.ram_total = self._add_value(ram_layout, "Kapasitas RAM: —", True)
        self.ram_used = self._add_value(ram_layout, "RAM sistem terpakai: —")
        ram_layout.addWidget(QLabel("Penggunaan RAM sistem"))
        self.ram_progress = QProgressBar()
        self.ram_progress.setRange(0, 100)
        self.ram_progress.setFormat("%p%")
        ram_layout.addWidget(self.ram_progress)
        self.app_ram = self._add_value(ram_layout, "RAM Dipakai Aplikasi Ini: — MB", True)

        self.gpu_names = self._add_value(gpu_layout, "Mendeteksi kartu grafis…", True)
        self.gpu_vram = self._add_value(gpu_layout, "VRAM: —")
        self.provider_status = self._add_value(gpu_layout, "ONNX Runtime: mendeteksi…", True)
        self.provider_names = self._add_value(gpu_layout, "Provider tersedia: —")
        self.hardware_note = QLabel("")
        self.hardware_note.setWordWrap(True)
        self.hardware_note.setStyleSheet("color:#FBBF24;font-size:11px;")
        gpu_layout.addWidget(self.hardware_note)
        self.clear_cache_button = QPushButton("🧹 Bersihkan Cache Memori (GC)")
        self.clear_cache_button.setObjectName("primaryButton")
        self.clear_cache_button.clicked.connect(self._clear_memory_cache)
        gpu_layout.addWidget(self.clear_cache_button)
        self.cache_status = QLabel("Cache gambar aktif akan dibersihkan tanpa menghapus foto sumber.")
        self.cache_status.setWordWrap(True)
        self.cache_status.setStyleSheet("color:#8C9AAF;font-size:11px;")
        gpu_layout.addWidget(self.cache_status)
        main_layout.addLayout(cards, 1)
        main_layout.addStretch(1)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(1500)
        self.refresh_timer.timeout.connect(self._refresh_usage)
        start_worker(self, SystemMonitor.hardware_info, on_result=self._show_hardware)

    @staticmethod
    def _make_card(title: str) -> tuple[HoverCard, QVBoxLayout]:
        card = HoverCard()
        layout = QVBoxLayout(card)
        heading = QLabel(title)
        heading.setStyleSheet("color:#7DD3FC;font-size:11px;font-weight:700;letter-spacing:1px;")
        layout.addWidget(heading)
        return card, layout

    @staticmethod
    def _add_value(layout: QVBoxLayout, text: str, prominent: bool = False) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        if prominent:
            label.setStyleSheet("color:#F1F7FF;font-size:16px;font-weight:700;")
        layout.addWidget(label)
        return label

    def showEvent(self, event):
        super().showEvent(event)
        if not self.refresh_timer.isActive():
            self._refresh_usage()
            self.refresh_timer.start()

    def hideEvent(self, event):
        self.refresh_timer.stop()
        super().hideEvent(event)

    def _refresh_usage(self):
        snapshot = self.monitor.sample()
        cpu = max(0.0, snapshot.cpu_percent)
        cpu_app = max(0.0, snapshot.process_cpu_percent)
        self.cpu_progress.setValue(round(min(100.0, cpu)))
        self.cpu_usage.setText(f"CPU sistem: {cpu:.1f}%")
        self.process_cpu.setText(f"CPU aplikasi ini: {cpu_app:.1f}%")

        total = snapshot.memory_total_bytes
        used = snapshot.memory_used_bytes
        percent = used * 100 / total if total else 0
        app_mb = snapshot.process_memory_bytes / (1024 ** 2)
        self.ram_total.setText(f"Kapasitas RAM: {_gigabytes(total)}")
        self.ram_used.setText(f"RAM sistem terpakai: {_gigabytes(used)} / {_gigabytes(total)}")
        self.ram_progress.setValue(round(min(100.0, percent)))
        self.app_ram.setText(f"RAM Dipakai Aplikasi Ini: {app_mb:.1f} MB")

    def _show_hardware(self, info: HardwareInfo):
        self.cpu_name.setText(info.cpu_name)
        self.cpu_cores.setText(
            f"Core fisik: {info.physical_cores}  ·  Thread logis: {info.logical_threads}"
        )
        if info.gpus:
            self.gpu_names.setText("\n".join(gpu.name for gpu in info.gpus))
            self.gpu_vram.setText("\n".join(
                f"VRAM {gpu.name}: {_gigabytes(gpu.vram_bytes)}"
                if gpu.vram_bytes is not None else f"VRAM {gpu.name}: tidak tersedia"
                for gpu in info.gpus
            ))
        else:
            self.gpu_names.setText("Kartu grafis tidak terdeteksi melalui WMI/CIM.")
            self.gpu_vram.setText("VRAM: tidak tersedia")
        self.provider_status.setText(f"ONNX Runtime: {info.onnx_status}")
        self.provider_names.setText(
            "Provider tersedia: " + (", ".join(info.onnx_providers) or "tidak tersedia")
        )
        self.hardware_note.setText(info.detection_note)

    def _clear_memory_cache(self):
        clear_callback = self.context.get("clear_memory_cache")
        if clear_callback:
            cleared_items, collected = clear_callback()
        else:
            cleared_items, collected = 0, gc.collect()
        self.cache_status.setText(
            f"Cache visual dibersihkan · {cleared_items} item dilepas · "
            f"GC mengumpulkan {collected} objek. Foto kerja tetap dipertahankan."
        )
