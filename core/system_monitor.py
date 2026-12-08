"""Lightweight hardware and process-usage sampling for the system monitor page."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from dataclasses import dataclass

import psutil


@dataclass(frozen=True)
class GPUInfo:
    name: str
    vram_bytes: int | None


@dataclass(frozen=True)
class HardwareInfo:
    cpu_name: str
    physical_cores: int
    logical_threads: int
    gpus: tuple[GPUInfo, ...]
    onnx_providers: tuple[str, ...]
    onnx_status: str
    detection_note: str


@dataclass(frozen=True)
class UsageSnapshot:
    cpu_percent: float
    process_cpu_percent: float
    memory_total_bytes: int
    memory_used_bytes: int
    process_memory_bytes: int


class SystemMonitor:
    """Samples psutil metrics and reads Windows hardware names without vendor SDKs."""

    def __init__(self):
        self._process = psutil.Process(os.getpid())
        psutil.cpu_percent(interval=None)
        self._process.cpu_percent(interval=None)

    def sample(self) -> UsageSnapshot:
        memory = psutil.virtual_memory()
        process_memory = self._process.memory_info().rss
        return UsageSnapshot(
            cpu_percent=psutil.cpu_percent(interval=None),
            process_cpu_percent=self._process.cpu_percent(interval=None),
            memory_total_bytes=memory.total,
            memory_used_bytes=memory.used,
            process_memory_bytes=process_memory,
        )

    @classmethod
    def hardware_info(cls) -> HardwareInfo:
        cpu_name, gpus, note = cls._read_hardware_names()
        providers, provider_status = cls._read_onnx_providers()
        return HardwareInfo(
            cpu_name=cpu_name,
            physical_cores=psutil.cpu_count(logical=False) or 0,
            logical_threads=psutil.cpu_count(logical=True) or 0,
            gpus=tuple(gpus),
            onnx_providers=tuple(providers),
            onnx_status=provider_status,
            detection_note=note,
        )

    @staticmethod
    def _read_hardware_names() -> tuple[str, list[GPUInfo], str]:
        cpu_name = platform.processor() or platform.machine() or "CPU tidak terdeteksi"
        gpus: list[GPUInfo] = []
        note = ""
        try:
            data = SystemMonitor._query_powershell()
            if data.get("cpu_name"):
                cpu_name = str(data["cpu_name"]).strip()
            raw_gpus = data.get("gpus", [])
            if isinstance(raw_gpus, dict):
                raw_gpus = [raw_gpus]
            for item in raw_gpus:
                if not isinstance(item, dict) or not item.get("name"):
                    continue
                vram = item.get("adapter_ram")
                gpus.append(GPUInfo(
                    name=str(item["name"]).strip(),
                    vram_bytes=int(vram) if vram not in (None, "") else None,
                ))
            return cpu_name, gpus, note
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            note = "PowerShell CIM tidak tersedia; mencoba WMIC."

        try:
            cpu_from_wmic, gpus = SystemMonitor._query_wmic()
            if cpu_from_wmic:
                cpu_name = cpu_from_wmic
            if not gpus and not cpu_from_wmic:
                note = "Nama perangkat tidak tersedia melalui CIM maupun WMIC."
        except (OSError, subprocess.SubprocessError, ValueError):
            note = "Nama perangkat tidak tersedia melalui CIM maupun WMIC."
        return cpu_name, gpus, note

    @staticmethod
    def _query_powershell() -> dict[str, object]:
        executable = shutil.which("powershell.exe") or shutil.which("powershell")
        if not executable:
            raise FileNotFoundError("PowerShell tidak ditemukan.")
        script = (
            "[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false); "
            "$cpu = Get-CimInstance -ClassName Win32_Processor -ErrorAction Stop | "
            "Select-Object -First 1 -ExpandProperty Name; "
            "$gpus = @(Get-CimInstance -ClassName Win32_VideoController -ErrorAction Stop | "
            "ForEach-Object { [PSCustomObject]@{ name = $_.Name; adapter_ram = $_.AdapterRAM } }); "
            "[PSCustomObject]@{ cpu_name = $cpu; gpus = $gpus } | "
            "ConvertTo-Json -Depth 4 -Compress"
        )
        result = subprocess.run(
            [executable, "-NoProfile", "-NonInteractive", "-Command", script],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        payload = json.loads(result.stdout.strip())
        if not isinstance(payload, dict):
            raise ValueError("Format keluaran CIM tidak valid.")
        return payload

    @staticmethod
    def _query_wmic() -> tuple[str, list[GPUInfo]]:
        executable = shutil.which("wmic")
        if not executable:
            raise FileNotFoundError("WMIC tidak ditemukan.")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        cpu_result = subprocess.run(
            [executable, "cpu", "get", "Name", "/value"],
            check=True, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=3, creationflags=creationflags,
        )
        cpu_name = next(
            (line.partition("=")[2].strip() for line in cpu_result.stdout.splitlines()
             if line.casefold().startswith("name=")),
            "",
        )
        gpu_result = subprocess.run(
            [executable, "path", "Win32_VideoController", "get", "Name,AdapterRAM", "/value"],
            check=True, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=3, creationflags=creationflags,
        )
        records: list[dict[str, str]] = []
        current: dict[str, str] = {}
        for line in gpu_result.stdout.splitlines():
            key, separator, value = line.partition("=")
            if separator:
                current[key.strip().casefold()] = value.strip()
            elif current:
                records.append(current)
                current = {}
        if current:
            records.append(current)
        gpus = [
            GPUInfo(
                name=record["name"],
                vram_bytes=int(record["adapterram"]) if record.get("adapterram", "").isdigit() else None,
            )
            for record in records if record.get("name")
        ]
        return cpu_name, gpus

    @staticmethod
    def _read_onnx_providers() -> tuple[list[str], str]:
        try:
            import onnxruntime as ort

            providers = list(ort.get_available_providers())
        except (ImportError, OSError, RuntimeError):
            return [], "ONNX Runtime tidak tersedia"
        if "DmlExecutionProvider" in providers:
            status = "DmlExecutionProvider · GPU Aktif"
        elif "CUDAExecutionProvider" in providers:
            status = "CUDAExecutionProvider · GPU Aktif"
        elif "CPUExecutionProvider" in providers:
            status = "CPUExecutionProvider · CPU Aktif"
        else:
            status = "Provider ONNX tidak terdeteksi"
        return providers, status
