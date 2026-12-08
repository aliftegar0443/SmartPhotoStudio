"""Defense-in-depth checks for image and model file access."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

from PIL import Image

MAX_IMAGE_PIXELS = 80_000_000
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

_SIGNATURES = {
    "JPEG": (lambda b: b.startswith(b"\xff\xd8\xff")),
    "PNG": (lambda b: b.startswith(b"\x89PNG\r\n\x1a\n")),
    "WEBP": (lambda b: len(b) >= 12 and b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
    "HEIC": (
        lambda b: len(b) >= 12
        and b[4:8] == b"ftyp"
        and b[8:12] in (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"),
    ),
}


class SecurityGuard:
    """Validate path scope, image type and model integrity before use."""

    @staticmethod
    def is_safe_path(path: str | Path, workspace: str | Path) -> bool:
        try:
            SecurityGuard.validate_path(path, workspace)
        except (PermissionError, FileNotFoundError):
            return False
        return True

    @staticmethod
    def validate_path(path: str | Path, workspace: str | Path) -> Path:
        candidate = Path(path).expanduser().resolve(strict=False)
        root = Path(workspace).expanduser().resolve(strict=True)
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise PermissionError(f"Path berada di luar folder kerja: {candidate}") from exc
        return candidate

    @classmethod
    def read_image_bytes(cls, path: str | Path, workspace: str | Path) -> bytes:
        safe_path = cls.validate_path(path, workspace)
        if not safe_path.is_file():
            raise FileNotFoundError(safe_path)
        data = safe_path.read_bytes()
        if not any(check(data[:16]) for check in _SIGNATURES.values()):
            raise ValueError(f"Magic bytes bukan JPEG, PNG, WEBP, atau HEIC: {safe_path.name}")
        try:
            with Image.open(io.BytesIO(data)) as image:
                width, height = image.size
                if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
                    raise ValueError(f"Dimensi gambar melampaui batas {MAX_IMAGE_PIXELS:,} piksel")
        except (OSError, Image.DecompressionBombError) as exc:
            raise ValueError(
                f"Gambar tidak dapat didekode atau format HEIC belum didukung decoder lokal: {safe_path.name}"
            ) from exc
        return data

    @classmethod
    def validate_image(cls, path: str | Path, workspace: str | Path) -> Path:
        safe_path = cls.validate_path(path, workspace)
        data = cls.read_image_bytes(safe_path, workspace)
        # read_image_bytes performs signature and pixel-count validation.
        return safe_path

    @classmethod
    def verify_model_sha256(
        cls, path: str | Path, workspace: str | Path, expected_sha256: str
    ) -> bool:
        model_path = cls.validate_path(path, workspace)
        if model_path.suffix.lower() != ".onnx" or not model_path.is_file():
            raise ValueError("Model harus berupa file .onnx lokal yang tersedia")
        hasher = hashlib.sha256()
        with model_path.open("rb") as model_file:
            for chunk in iter(lambda: model_file.read(1024 * 1024), b""):
                hasher.update(chunk)
        digest = hasher.hexdigest()
        if digest.lower() != expected_sha256.strip().lower():
            raise ValueError("SHA-256 model ONNX tidak cocok")
        return True
