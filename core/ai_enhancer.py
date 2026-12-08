"""Offline OpenCV enhancement with an optional checksummed local ONNX model."""

from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QObject, Signal

from .analyzer import CATEGORIES, PhotoAnalysis
from .image_processor import ImageProcessor
from .security_guard import MAX_IMAGE_PIXELS, SecurityGuard


def recover_highlights_selective(image: np.ndarray) -> np.ndarray:
    if (
        image.ndim != 3
        or image.shape[2] != 3
        or image.dtype != np.uint8
        or image.shape[0] == 0
        or image.shape[1] == 0
    ):
        raise ValueError("Gambar highlight harus berupa array BGR uint8 tiga kanal.")

    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
    original_lightness = lab[:, :, 0].copy()
    if not np.any(original_lightness > 165):
        return image.copy()

    levels = np.arange(256, dtype=np.float32)
    highlight_distance = np.maximum(levels - 165.0, 0.0)
    soft_knee_lut = 165.0 + 45.0 * (
        1.0 - np.exp(-highlight_distance / 90.0)
    ) / (1.0 - np.exp(-1.0))

    height, width = original_lightness.shape
    tile_size = 512
    blur_radius = 10
    for top in range(0, height, tile_size):
        bottom = min(height, top + tile_size)
        extended_top = max(0, top - blur_radius)
        extended_bottom = min(height, bottom + blur_radius)
        for left in range(0, width, tile_size):
            right = min(width, left + tile_size)
            tile_lightness = original_lightness[top:bottom, left:right]
            if not np.any(tile_lightness > 165):
                continue
            extended_left = max(0, left - blur_radius)
            extended_right = min(width, right + blur_radius)

            extended_lightness = original_lightness[
                extended_top:extended_bottom, extended_left:extended_right
            ].astype(np.float32)
            transition = np.clip(
                (extended_lightness - 165.0) / 90.0, 0.0, 1.0
            )
            smoothstep_mask = transition * transition
            transition *= -2.0
            transition += 3.0
            smoothstep_mask *= transition
            blurred_mask = cv2.GaussianBlur(smoothstep_mask, (21, 21), 0)

            tile_top = top - extended_top
            tile_bottom = tile_top + bottom - top
            tile_left = left - extended_left
            tile_right = tile_left + right - left
            tile_slice = np.s_[tile_top:tile_bottom, tile_left:tile_right]
            highlight_mask = blurred_mask[tile_slice].copy()
            highlight_mask *= smoothstep_mask[tile_slice]

            tile_lightness_float = tile_lightness.astype(np.float32)
            target_lightness = soft_knee_lut[tile_lightness]
            recovered_lightness = tile_lightness_float + (
                target_lightness - tile_lightness_float
            ) * highlight_mask
            lab[top:bottom, left:right, 0] = np.clip(
                recovered_lightness, 0, 255
            ).astype(np.uint8)

            tile_a = lab[top:bottom, left:right, 1].astype(np.float32) - 128.0
            tile_b = lab[top:bottom, left:right, 2].astype(np.float32) - 128.0
            chroma = np.hypot(tile_a, tile_b)
            washed_out = np.clip((32.0 - chroma) / 32.0, 0.0, 1.0)
            saturation_gain = 1.0 + 0.28 * highlight_mask * washed_out
            lab[top:bottom, left:right, 1] = np.clip(
                128.0 + tile_a * saturation_gain, 0, 255
            ).astype(np.uint8)
            lab[top:bottom, left:right, 2] = np.clip(
                128.0 + tile_b * saturation_gain, 0, 255
            ).astype(np.uint8)

    recovered = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    for top in range(0, height, tile_size):
        bottom = min(height, top + tile_size)
        for left in range(0, width, tile_size):
            right = min(width, left + tile_size)
            inactive = original_lightness[top:bottom, left:right] <= 165
            recovered_tile = recovered[top:bottom, left:right]
            recovered_tile[inactive] = image[top:bottom, left:right][inactive]
    return recovered


class AIEnhancer:
    def __init__(self, workspace: str | Path, models_dir: str | Path | None = None):
        self.workspace = Path(workspace).resolve(strict=True)
        self.models_dir = Path(models_dir or self.workspace / "models").resolve(strict=False)

    def _read(self, path: str | Path) -> np.ndarray:
        raw = SecurityGuard.read_image_bytes(path, self.workspace)
        image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"Gambar tidak dapat didekode oleh OpenCV: {path}")
        return image

    @staticmethod
    def _auto_white_balance(image: np.ndarray) -> np.ndarray:
        """Blend Gray World and Shades-of-Gray gains with bounds to protect stylized color."""
        channels = image.astype(np.float32)
        gray_world = np.mean(channels, axis=(0, 1))
        p = 6.0
        shades = np.power(np.mean(np.power(channels, p), axis=(0, 1)), 1.0 / p)
        neutral = float(np.mean(gray_world))
        gray_gains = neutral / np.maximum(gray_world, 1.0)
        shade_neutral = float(np.mean(shades))
        shades_gains = shade_neutral / np.maximum(shades, 1.0)
        gains = np.clip(0.55 * gray_gains + 0.45 * shades_gains, 0.78, 1.28)
        balanced = channels * gains.reshape(1, 1, 3)
        return np.clip(0.62 * balanced + 0.38 * channels, 0, 255).astype(np.uint8)

    @staticmethod
    def _gamma_correct_lightness(lightness: np.ndarray, gamma: float) -> np.ndarray:
        lut = np.clip(
            np.power(
                np.arange(256, dtype=np.float32) / 255.0,
                1.0 / gamma,
            ) * 255.0,
            0,
            255,
        ).astype(np.uint8)
        return cv2.LUT(lightness, lut)

    @staticmethod
    def _adaptive_gamma(image: np.ndarray) -> np.ndarray:
        lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
        mean = float(np.mean(lab[:, :, 0])) / 255.0
        if mean < 0.48:
            gamma = float(np.clip(np.log(0.52) / np.log(max(mean, 0.02)), 0.58, 0.92))
        elif mean > 0.78:
            gamma = float(np.clip(np.log(0.72) / np.log(min(mean, 0.99)), 1.02, 1.28))
        else:
            return image
        lut = np.clip(np.power(np.arange(256, dtype=np.float32) / 255.0, gamma) * 255,
                      0, 255).astype(np.uint8)
        return cv2.LUT(image, lut)

    @staticmethod
    def _clahe_lightness(image: np.ndarray, clip_limit: float) -> np.ndarray:
        lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
        lightness, a, b = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(8, 8))
        lightness = clahe.apply(lightness)
        return cv2.cvtColor(cv2.merge((lightness, a, b)), cv2.COLOR_LAB2BGR)

    @staticmethod
    def _unsharp_mask(image: np.ndarray, amount: float, sigma: float = 1.15) -> np.ndarray:
        lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
        lightness, a, b = cv2.split(lab)
        low_frequency = cv2.GaussianBlur(lightness, (0, 0), sigma)
        sharpened = cv2.addWeighted(lightness, 1.0 + amount, low_frequency, -amount, 0)
        return cv2.cvtColor(cv2.merge((sharpened, a, b)), cv2.COLOR_LAB2BGR)

    def _base_rescue(self, image: np.ndarray) -> np.ndarray:
        image = self._auto_white_balance(image)
        image = self._adaptive_gamma(image)
        image = self._clahe_lightness(image, clip_limit=2.0)
        image = cv2.bilateralFilter(image, d=7, sigmaColor=38, sigmaSpace=38)
        return self._unsharp_mask(image, amount=0.48)

    @staticmethod
    def _richardson_lucy(image: np.ndarray, iterations: int = 6) -> np.ndarray:
        """Bounded Gaussian-PSF Richardson-Lucy deconvolution on a reduced working copy."""
        height, width = image.shape[:2]
        scale = min(1.0, 1280 / max(height, width))
        reduced = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else image
        kernel = cv2.getGaussianKernel(7, 1.15)
        psf = kernel @ kernel.T
        psf /= psf.sum()
        psf = psf.astype(np.float32)
        source = reduced.astype(np.float32) / 255.0
        estimate = np.maximum(source.copy(), 1e-4)
        for _ in range(iterations):
            blurred = cv2.filter2D(estimate, -1, psf)
            ratio = source / np.maximum(blurred, 1e-4)
            correction = cv2.filter2D(ratio, -1, psf[::-1, ::-1])
            estimate *= np.clip(correction, 0.25, 4.0)
            np.clip(estimate, 0, 1, out=estimate)
        result = np.clip(estimate * 255, 0, 255).astype(np.uint8)
        if scale < 1:
            result = cv2.resize(result, (width, height), interpolation=cv2.INTER_CUBIC)
        return result

    @staticmethod
    def _wiener_deblur(image: np.ndarray, regularization: float = 0.018) -> np.ndarray:
        """Apply a regularized Gaussian-PSF Wiener filter on a bounded working copy."""
        height, width = image.shape[:2]
        scale = min(1.0, 1280 / max(height, width))
        working = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) \
            if scale < 1 else image
        h, w = working.shape[:2]
        psf = cv2.getGaussianKernel(7, 1.15)
        psf = psf @ psf.T
        padded = np.zeros((h, w), dtype=np.float32)
        kh, kw = psf.shape
        top, left = (h - kh) // 2, (w - kw) // 2
        padded[top:top + kh, left:left + kw] = psf
        padded = np.fft.ifftshift(padded)
        transfer = np.fft.fft2(padded)
        wiener = np.conj(transfer) / (np.abs(transfer) ** 2 + regularization)
        restored = np.empty_like(working)
        for channel in range(3):
            source = working[:, :, channel].astype(np.float32) / 255.0
            spectrum = np.fft.fft2(source)
            estimate = np.fft.ifft2(spectrum * wiener).real
            estimate = np.clip(estimate, 0, 1)
            restored[:, :, channel] = np.clip(estimate * 255, 0, 255).astype(np.uint8)
        restored = cv2.addWeighted(working, 0.68, restored, 0.32, 0)
        if scale < 1:
            restored = cv2.resize(restored, (width, height), interpolation=cv2.INTER_CUBIC)
        return restored

    @staticmethod
    def _multiscale_detail(image: np.ndarray) -> np.ndarray:
        source = image.astype(np.float32)
        fine = source - cv2.GaussianBlur(source, (0, 0), 0.8)
        broad = source - cv2.GaussianBlur(source, (0, 0), 2.4)
        return np.clip(source + 0.42 * fine + 0.18 * broad, 0, 255).astype(np.uint8)

    @staticmethod
    def _super_resolution_sharpen(image: np.ndarray) -> np.ndarray:
        height, width = image.shape[:2]
        factor = min(1.5, (MAX_IMAGE_PIXELS / max(1, height * width)) ** 0.5)
        if factor <= 1.02:
            return image
        enlarged = cv2.resize(image, (round(width * factor), round(height * factor)),
                              interpolation=cv2.INTER_LANCZOS4)
        return AIEnhancer._unsharp_mask(enlarged, amount=0.22, sigma=0.8)

    def _try_local_onnx(self, image: np.ndarray) -> np.ndarray:
        safe_models_dir = SecurityGuard.validate_path(self.models_dir, self.workspace)
        candidates = sorted(safe_models_dir.glob("*.onnx")) if safe_models_dir.is_dir() else []
        if not candidates:
            return image
        model_path = SecurityGuard.validate_path(candidates[0], self.workspace)
        checksum_path = SecurityGuard.validate_path(
            model_path.with_suffix(model_path.suffix + ".sha256"), self.workspace
        )
        if not checksum_path.is_file():
            logging.warning("Model %s dilewati: file checksum .sha256 tidak ditemukan", model_path.name)
            return image
        checksum_text = checksum_path.read_text(encoding="ascii").strip()
        expected_sha256 = checksum_text.split()[0] if checksum_text else ""
        if len(expected_sha256) != 64 or any(
            character not in "0123456789abcdefABCDEF" for character in expected_sha256
        ):
            raise ValueError(f"Checksum SHA-256 tidak valid: {checksum_path.name}")
        SecurityGuard.verify_model_sha256(model_path, self.workspace, expected_sha256)
        try:
            import onnxruntime as ort

            session = ort.InferenceSession(
                str(model_path), providers=["DmlExecutionProvider", "CPUExecutionProvider"]
            )
            input_meta = session.get_inputs()[0]
            rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
            tensor = np.transpose(rgb, (2, 0, 1))[None, ...]
            output = np.squeeze(session.run(None, {input_meta.name: tensor})[0])
            if output.ndim != 3:
                raise ValueError(f"Output model ONNX tidak valid: bentuk {output.shape}")
            if output.shape[0] in (1, 3, 4):
                output = np.transpose(output[:3], (1, 2, 0))
            elif output.shape[-1] in (1, 3, 4):
                output = output[:, :, :3]
            else:
                raise ValueError(f"Model ONNX harus menghasilkan 3 channel: {output.shape}")
            if output.shape[:2] != image.shape[:2]:
                output = cv2.resize(output, (image.shape[1], image.shape[0]))
            if float(output.max()) <= 1.5:
                output *= 255
            return cv2.cvtColor(np.clip(output, 0, 255).astype(np.uint8), cv2.COLOR_RGB2BGR)
        except (ImportError, RuntimeError, IndexError, OSError) as exc:
            logging.warning("Model ONNX gagal dijalankan; memakai pipeline OpenCV: %s", exc)
            return image

    def auto_rescue(self, path: str | Path) -> np.ndarray:
        return self.auto_rescue_image(self._read(path))

    def auto_rescue_image(self, image: np.ndarray, use_model: bool = True) -> np.ndarray:
        if image.ndim != 3 or image.shape[2] != 3 or image.dtype != np.uint8:
            raise ValueError("Gambar enhancement harus berupa array BGR uint8 tiga kanal.")
        lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
        lightness, channel_a, channel_b = cv2.split(lab)
        mean_l = float(np.mean(lightness))

        if mean_l < 95:
            gamma = float(np.clip(115.0 / max(mean_l, 40.0), 1.05, 1.45))
            corrected_l = self._gamma_correct_lightness(lightness, gamma)
            corrected_l = cv2.createCLAHE(
                clipLimit=1.4, tileGridSize=(8, 8)
            ).apply(corrected_l)
            corrected = cv2.cvtColor(
                cv2.merge((corrected_l, channel_a, channel_b)),
                cv2.COLOR_LAB2BGR,
            )
            result = cv2.addWeighted(corrected, 0.6, image, 0.4, 0)
        elif mean_l > 165:
            corrected_l = self._gamma_correct_lightness(lightness, gamma=0.85)
            center = float(np.mean(corrected_l))
            corrected_l = np.clip(
                (corrected_l.astype(np.float32) - center) * 1.06 + center,
                0,
                255,
            ).astype(np.uint8)
            corrected = cv2.cvtColor(
                cv2.merge((corrected_l, channel_a, channel_b)),
                cv2.COLOR_LAB2BGR,
            )
            result = cv2.addWeighted(corrected, 0.8, image, 0.2, 0)
        else:
            balanced = self._auto_white_balance(image)
            result = cv2.addWeighted(image, 0.7, balanced, 0.3, 0)
            hsv = cv2.cvtColor(result, cv2.COLOR_BGR2HSV).astype(np.float32)
            hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 1.10, 0, 255)
            result = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
            result = cv2.bilateralFilter(
                result, d=5, sigmaColor=22, sigmaSpace=22
            )
            result = self._unsharp_mask(result, amount=0.12, sigma=1.0)

        return self._try_local_onnx(result) if use_model else result

    def force_recover(self, path: str | Path) -> np.ndarray:
        image = self._base_rescue(self._read(path))
        image = self._richardson_lucy(image)
        image = self._wiener_deblur(image)
        image = self._multiscale_detail(image)
        image = self._super_resolution_sharpen(image)
        return self._try_local_onnx(image)

    @staticmethod
    def encode_jpeg(image: np.ndarray, quality: int = 92) -> bytes:
        ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if not ok:
            raise OSError("Gagal menyimpan hasil enhancement")
        return data.tobytes()


class AIEnhanceWorker(QObject):
    """Enhance and move each photo in sequence, reporting completed items immediately."""

    photo_thumbnail_ready = Signal(str, object)
    photo_rescued = Signal(str, str)
    progress = Signal(int, int, str)
    failed = Signal(str)
    finished = Signal()

    def __init__(
        self, workspace: str | Path, entries: list[PhotoAnalysis], force: bool = False
    ):
        super().__init__()
        self.workspace = Path(workspace).resolve(strict=True)
        self.entries = list(entries)
        self.force = force

    @staticmethod
    def _thumbnail(image: np.ndarray):
        from PySide6.QtGui import QImage

        height, width = image.shape[:2]
        scale = min(1.0, 360 / max(height, width))
        if scale < 1:
            image = cv2.resize(
                image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA
            )
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        height, width, channels = rgb.shape
        return QImage(
            rgb.data, width, height, channels * width, QImage.Format.Format_RGB888
        ).copy()

    def run(self):
        try:
            enhancer = AIEnhancer(self.workspace)
            processor = ImageProcessor(self.workspace)
            good_dir = SecurityGuard.validate_path(
                self.workspace / CATEGORIES[0], self.workspace
            )
            good_dir.mkdir(parents=True, exist_ok=True)

            for index, entry in enumerate(self.entries, 1):
                old_path = SecurityGuard.validate_path(entry.path, self.workspace)
                if not SecurityGuard.is_safe_path(old_path, self.workspace):
                    raise PermissionError(f"Path foto tidak aman: {old_path}")
                if not old_path.is_file():
                    raise FileNotFoundError(old_path)
                image = (
                    enhancer.force_recover(old_path)
                    if self.force
                    else enhancer.auto_rescue(old_path)
                )
                suffix = 0
                while True:
                    suffix_text = "_recovered" if suffix == 0 else f"_recovered_{suffix}"
                    destination = SecurityGuard.validate_path(
                        good_dir / f"{old_path.stem}{suffix_text}.jpg", self.workspace
                    )
                    if not destination.exists():
                        break
                    suffix += 1
                if not SecurityGuard.is_safe_path(destination, self.workspace):
                    raise PermissionError(f"Path tujuan tidak aman: {destination}")

                thumbnail = self._thumbnail(image)
                exported = processor.export(image, destination)
                exported = SecurityGuard.validate_path(exported, self.workspace)
                try:
                    os.remove(old_path)
                except OSError:
                    if SecurityGuard.is_safe_path(exported, self.workspace):
                        exported.unlink(missing_ok=True)
                    raise

                self.photo_thumbnail_ready.emit(str(exported), thumbnail)
                self.photo_rescued.emit(str(old_path), str(exported))
                self.progress.emit(index, len(self.entries), old_path.name)
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.finished.emit()
