"""Build a Windows onedir executable without writing build intermediates into source."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from core.icon_generator import ensure_app_icons
from core.path_helper import resource_path


PROJECT_ROOT = Path(__file__).resolve().parent


def build_exe() -> Path:
    assets_dir = PROJECT_ROOT / "assets"
    models_dir = PROJECT_ROOT / "models"
    if not models_dir.is_dir():
        raise FileNotFoundError(f"Models directory not found: {models_dir}")

    ensure_app_icons(assets_dir)
    icon_path = resource_path("assets/app_icon.ico")
    temp_root = Path(tempfile.gettempdir()) / "SmartPhotoStudio-pyinstaller"
    work_path = temp_root / "work"
    spec_path = temp_root / "spec"
    work_path.mkdir(parents=True, exist_ok=True)
    spec_path.mkdir(parents=True, exist_ok=True)

    data_separator = ";" if sys.platform == "win32" else ":"
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--noconsole",
        "--onedir",
        "--name",
        "Smart Photo Studio",
        "--icon",
        icon_path,
        "--add-data",
        f"{assets_dir}{data_separator}assets",
        "--add-data",
        f"{models_dir}{data_separator}models",
        "--distpath",
        str(PROJECT_ROOT / "dist"),
        "--workpath",
        str(work_path),
        "--specpath",
        str(spec_path),
        str(PROJECT_ROOT / "main.py"),
    ]
    subprocess.run(command, cwd=PROJECT_ROOT, check=True)
    return PROJECT_ROOT / "dist" / "Smart Photo Studio" / "Smart Photo Studio.exe"


if __name__ == "__main__":
    print(f"Built executable: {build_exe()}")
