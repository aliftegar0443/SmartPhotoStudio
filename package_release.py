"""Build and archive a shareable Windows release."""

from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path

from build_exe import PROJECT_ROOT, build_exe


ARCHIVE_NAME = "SmartPhotoStudio-Windows-x64.zip"


def package_release() -> Path:
    executable = build_exe()
    app_directory = executable.parent
    if not executable.is_file():
        raise FileNotFoundError(f"Build executable was not created: {executable}")

    archive_path = PROJECT_ROOT / "dist" / ARCHIVE_NAME
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(
        archive_path, mode="w", compression=zipfile.ZIP_DEFLATED
    ) as archive:
        for path in sorted(app_directory.rglob("*")):
            if path.is_file():
                archive.write(
                    path,
                    Path(app_directory.name) / path.relative_to(app_directory),
                )

    if not archive_path.is_file() or archive_path.stat().st_size == 0:
        raise OSError(f"Release archive was not created correctly: {archive_path}")
    return archive_path


if __name__ == "__main__":
    try:
        print(f"Release archive: {package_release()}")
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"Release packaging failed: {exc}", file=sys.stderr)
        raise
