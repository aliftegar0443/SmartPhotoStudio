"""Build the release ZIP and, when available, compile the Inno Setup installer."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from build_exe import PROJECT_ROOT
from build_release import build_release


INSTALLER_NAME = "SmartPhotoStudio-Setup-v1.0.exe"


def find_iscc() -> Path | None:
    candidates = [
        os.environ.get("INNO_SETUP_COMPILER"),
        shutil.which("ISCC.exe"),
        str(Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
            / "Inno Setup 6" / "ISCC.exe"),
        str(Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
            / "Inno Setup 6" / "ISCC.exe"),
    ]
    for candidate in candidates:
        if candidate:
            compiler = Path(candidate).expanduser()
            if compiler.is_file():
                return compiler.resolve()
    return None


def build_installer() -> Path | None:
    archive_path = build_release()
    compiler = find_iscc()
    if compiler is None:
        print(
            "Inno Setup (ISCC.exe) was not found. "
            f"The release ZIP is available at: {archive_path}"
        )
        return None

    script_path = PROJECT_ROOT / "installer.iss"
    subprocess.run(
        [str(compiler), str(script_path)],
        cwd=PROJECT_ROOT,
        check=True,
    )
    installer_path = PROJECT_ROOT / "dist" / INSTALLER_NAME
    if not installer_path.is_file() or installer_path.stat().st_size == 0:
        raise OSError(f"Inno Setup did not create the installer: {installer_path}")
    return installer_path


if __name__ == "__main__":
    installer_path = build_installer()
    if installer_path:
        print(f"Installer created: {installer_path}")
