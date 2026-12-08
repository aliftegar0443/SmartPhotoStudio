"""Install a Windows desktop shortcut for the source checkout."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from core.icon_generator import ensure_app_icons
from core.path_helper import resource_path


PROJECT_ROOT = Path(__file__).resolve().parent


def _ps_quote(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def install_desktop_shortcut() -> Path:
    if os.name != "nt":
        raise OSError("Desktop shortcut installation is supported on Windows only.")

    assets = PROJECT_ROOT / "assets"
    ensure_app_icons(assets)
    icon_path = Path(resource_path("assets/app_icon.ico"))
    pythonw_path = PROJECT_ROOT / "venv" / "Scripts" / "pythonw.exe"
    script_path = PROJECT_ROOT / "main.py"
    if not pythonw_path.is_file():
        raise FileNotFoundError(f"Virtual environment launcher not found: {pythonw_path}")
    if not script_path.is_file():
        raise FileNotFoundError(f"Application entry point not found: {script_path}")
    if not icon_path.is_file():
        raise FileNotFoundError(f"Application icon not found: {icon_path}")

    desktop = Path(os.path.join(os.environ["USERPROFILE"], "Desktop"))
    desktop.mkdir(parents=True, exist_ok=True)
    shortcut_path = desktop / "Smart Photo Studio.lnk"

    powershell = shutil.which("powershell.exe") or "powershell.exe"
    command = "\n".join((
        "$ErrorActionPreference = 'Stop'",
        "$shell = New-Object -ComObject WScript.Shell",
        f"$shortcut = $shell.CreateShortcut({_ps_quote(shortcut_path)})",
        f"$shortcut.TargetPath = {_ps_quote(pythonw_path)}",
        f"$shortcut.Arguments = {_ps_quote('main.py')}",
        f"$shortcut.WorkingDirectory = {_ps_quote(PROJECT_ROOT)}",
        f"$shortcut.IconLocation = {_ps_quote(str(icon_path) + ',0')}",
        "$shortcut.Description = 'Launch Smart Photo Studio'",
        "$shortcut.Save()",
        f"if (-not (Test-Path {_ps_quote(shortcut_path)})) {{ throw 'Shortcut was not created.' }}",
        f"Write-Output {_ps_quote(shortcut_path)}",
    ))
    result = subprocess.run(
        [
            powershell, "-NoLogo", "-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-Command", command,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    print(result.stdout.strip())
    return shortcut_path


if __name__ == "__main__":
    install_desktop_shortcut()
