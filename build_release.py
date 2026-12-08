"""Build the Windows application and create its distributable ZIP archive."""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from build_exe import PROJECT_ROOT, build_exe


ARCHIVE_NAME = "SmartPhotoStudio-Windows-x64.zip"


def build_release() -> Path:
    executable = build_exe()
    app_directory = executable.parent
    if not executable.is_file():
        raise FileNotFoundError(f"PyInstaller did not create the executable: {executable}")

    dist_directory = PROJECT_ROOT / "dist"
    dist_directory.mkdir(parents=True, exist_ok=True)
    archive_path = Path(shutil.make_archive(
        str(dist_directory / ARCHIVE_NAME.removesuffix(".zip")),
        "zip",
        root_dir=dist_directory,
        base_dir=app_directory.name,
    ))
    if not archive_path.is_file() or archive_path.stat().st_size == 0:
        raise OSError(f"Release ZIP is missing or empty: {archive_path}")
    with zipfile.ZipFile(archive_path) as archive:
        if archive.testzip() is not None:
            raise OSError(f"Release ZIP failed its integrity check: {archive_path}")
        expected_executable = Path(app_directory.name) / executable.name
        if expected_executable.as_posix() not in archive.namelist():
            raise OSError(f"Release ZIP is missing {expected_executable}")
    return archive_path


if __name__ == "__main__":
    print(f"Release package created: {build_release()}")
