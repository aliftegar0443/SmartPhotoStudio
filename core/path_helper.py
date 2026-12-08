"""Resolve bundled resources and keep the process rooted at the app directory."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def resource_path(relative_path: str) -> str:
    """Return a resource path for source runs and PyInstaller bundles."""
    frozen = bool(getattr(sys, "frozen", False))
    app_root = (
        Path(sys.executable).resolve().parent
        if frozen else Path(__file__).resolve().parent.parent
    )
    os.chdir(app_root)

    bundle_root = Path(getattr(sys, "_MEIPASS", app_root) or app_root)
    return str(bundle_root / relative_path)
