"""Non-destructive image adjustments and guarded export helpers."""

from __future__ import annotations

from collections.abc import Mapping
import os
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .security_guard import SecurityGuard


SLIDERS = {
    "Exposure": (-4, 4), "Contrast": (-100, 100), "Highlights": (-100, 100),
    "Shadows": (-100, 100), "Whites": (-100, 100), "Blacks": (-100, 100),
    "Temp": (-100, 100), "Tint": (-100, 100), "Vibrance": (-100, 100),
    "Saturation": (-100, 100), "Sharpness": (0, 100), "Clarity": (0, 100),
    "Denoise": (0, 100), "Vignette": (0, 100), "Dehaze": (0, 100),
}


class ImageProcessor:
    def __init__(self, workspace: str | Path):
        self.workspace = Path(workspace).resolve(strict=True)

    def load(self, path: str | Path) -> np.ndarray:
        raw = SecurityGuard.read_image_bytes(path, self.workspace)
        image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"Gambar tidak dapat didekode: {path}")
        return image

    @staticmethod
    def apply(image: np.ndarray, adjustments: dict[str, float]) -> np.ndarray:
        return ImageProcessor._apply(image, adjustments, fast=False)

    @staticmethod
    def make_preview(image: np.ndarray, max_dimension: int = 1280) -> np.ndarray:
        if max_dimension < 1:
            raise ValueError("Ukuran maksimum pratinjau harus lebih dari nol.")
        height, width = image.shape[:2]
        scale = min(1.0, max_dimension / max(height, width))
        if scale == 1.0:
            return image.copy()
        return cv2.resize(
            image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA
        )

    @staticmethod
    def apply_preview(image: np.ndarray, adjustments: dict[str, float]) -> np.ndarray:
        height, width = image.shape[:2]
        if max(height, width) > 1280:
            image = ImageProcessor.make_preview(image)
        return ImageProcessor._apply(image, adjustments, fast=True)

    @staticmethod
    def _apply(image: np.ndarray, adjustments: dict[str, float], fast: bool) -> np.ndarray:
        result = image.copy()
        exposure = float(adjustments.get("Exposure", 0))
        result = np.clip(result.astype(np.float32) * (2 ** exposure), 0, 255).astype(np.uint8)
        lab = cv2.cvtColor(result, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        contrast = float(adjustments.get("Contrast", 0))
        alpha = max(0.0, 1 + contrast / 100)
        l = np.clip((l.astype(np.float32) - 128) * alpha + 128, 0, 255).astype(np.uint8)
        shadows = float(adjustments.get("Shadows", 0))
        highlights = float(adjustments.get("Highlights", 0))
        whites = float(adjustments.get("Whites", 0))
        blacks = float(adjustments.get("Blacks", 0))
        luminance = l.astype(np.float32) / 255
        l = np.clip(l.astype(np.float32) + shadows * (1 - luminance) -
                    highlights * luminance
                    + whites * np.clip((luminance - 0.72) / 0.28, 0, 1)
                    + blacks * np.clip((0.28 - luminance) / 0.28, 0, 1),
                    0, 255).astype(np.uint8)
        result = cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR)
        temp, tint = adjustments.get("Temp", 0), adjustments.get("Tint", 0)
        result = result.astype(np.float32)
        result[:, :, 2] += float(temp) * 0.35
        result[:, :, 0] -= float(temp) * 0.35
        result[:, :, 1] += float(tint) * 0.2
        result = np.clip(result, 0, 255).astype(np.uint8)
        hsv = cv2.cvtColor(result, cv2.COLOR_BGR2HSV).astype(np.float32)
        saturation = float(adjustments.get("Saturation", 0)) / 100
        vibrance = float(adjustments.get("Vibrance", 0)) / 100
        sat = hsv[:, :, 1] / 255
        hsv[:, :, 1] = np.clip(hsv[:, :, 1] * (1 + saturation + vibrance * (1 - sat)), 0, 255)
        result = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
        denoise = int(adjustments.get("Denoise", 0))
        if denoise > 0:
            if fast:
                diameter = 3 if denoise < 45 else 5
                result = cv2.bilateralFilter(
                    result, diameter, max(8, denoise * 0.8), max(8, denoise * 0.8)
                )
            else:
                result = cv2.fastNlMeansDenoisingColored(
                    result, None, denoise / 12, denoise / 12, 7, 21
                )
        sharpness = float(adjustments.get("Sharpness", 0))
        clarity = float(adjustments.get("Clarity", 0))
        if sharpness or clarity:
            blur = cv2.GaussianBlur(result, (0, 0), 1.1 + clarity / 40)
            result = cv2.addWeighted(result, 1 + (sharpness + clarity) / 100, blur,
                                     -(sharpness + clarity) / 100, 0)
        dehaze = float(adjustments.get("Dehaze", 0))
        if dehaze:
            lab = cv2.cvtColor(result, cv2.COLOR_BGR2LAB)
            lightness, a, b = cv2.split(lab)
            percentiles = (1 + dehaze * 0.02, 99 - dehaze * 0.02)
            if fast:
                histogram = np.bincount(lightness.ravel(), minlength=256)
                cumulative = np.cumsum(histogram)
                pixel_count = lightness.size
                low = int(np.searchsorted(cumulative, pixel_count * percentiles[0] / 100))
                high = int(np.searchsorted(cumulative, pixel_count * percentiles[1] / 100))
            else:
                low, high = np.percentile(lightness, percentiles)
            if high > low:
                lightness = np.clip((lightness.astype(np.float32) - low) *
                                    255 / (high - low), 0, 255).astype(np.uint8)
                result = cv2.cvtColor(cv2.merge((lightness, a, b)), cv2.COLOR_LAB2BGR)
        vignette = float(adjustments.get("Vignette", 0))
        if vignette:
            height, width = result.shape[:2]
            x = np.linspace(-1, 1, width, dtype=np.float32)
            y = np.linspace(-1, 1, height, dtype=np.float32)
            xx, yy = np.meshgrid(x, y)
            mask = np.clip(1 - (vignette / 100) * (xx * xx + yy * yy) * 0.48, 0.35, 1)
            result = np.clip(result.astype(np.float32) * mask[:, :, None], 0, 255).astype(np.uint8)
        return result

    @staticmethod
    def apply_preset(image: np.ndarray, preset: Mapping[str, object] | None) -> np.ndarray:
        if not preset:
            return image.copy()
        result = image.copy()
        gamma = float(preset.get("curve_gamma", 1.0))
        if gamma <= 0:
            raise ValueError("Gamma preset harus lebih besar dari nol.")
        if gamma != 1.0:
            lab = cv2.cvtColor(result, cv2.COLOR_BGR2LAB)
            lightness, a, b = cv2.split(lab)
            lookup = np.clip(
                np.power(np.arange(256, dtype=np.float32) / 255, gamma) * 255,
                0, 255,
            ).astype(np.uint8)
            lightness = cv2.LUT(lightness, lookup)
            result = cv2.cvtColor(cv2.merge((lightness, a, b)), cv2.COLOR_LAB2BGR)

        shadow_tint = np.asarray(preset.get("shadow_tint", (0, 0, 0)), dtype=np.float32)
        highlight_tint = np.asarray(preset.get("highlight_tint", (0, 0, 0)), dtype=np.float32)
        if np.any(shadow_tint) or np.any(highlight_tint):
            lightness = cv2.cvtColor(result, cv2.COLOR_BGR2LAB)[:, :, 0].astype(np.float32) / 255
            shadows = ((1 - lightness) ** 2)[:, :, None]
            highlights = (lightness ** 2)[:, :, None]
            result = np.clip(
                result.astype(np.float32)
                + shadows * shadow_tint.reshape(1, 1, 3)
                + highlights * highlight_tint.reshape(1, 1, 3),
                0, 255,
            ).astype(np.uint8)
        return result

    @staticmethod
    def apply_transform(
        image: np.ndarray, operation: str, ratio: tuple[int, int] | None = None,
    ) -> np.ndarray:
        if operation == "crop":
            if not ratio or ratio[0] < 1 or ratio[1] < 1:
                raise ValueError("Rasio crop tidak valid.")
            height, width = image.shape[:2]
            target_ratio = ratio[0] / ratio[1]
            if width / height > target_ratio:
                crop_width = max(1, round(height * target_ratio))
                left = (width - crop_width) // 2
                return image[:, left:left + crop_width].copy()
            crop_height = max(1, round(width / target_ratio))
            top = (height - crop_height) // 2
            return image[top:top + crop_height, :].copy()
        if operation == "rotate-left":
            return cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)
        if operation == "rotate-right":
            return cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
        if operation == "flip":
            return cv2.flip(image, 1)
        raise ValueError(f"Transformasi tidak dikenal: {operation}")

    @staticmethod
    def crop_rotate(image: np.ndarray, crop: tuple[int, int, int, int] | None = None,
                    rotation: int = 0) -> np.ndarray:
        result = image
        if crop:
            x, y, width, height = crop
            x, y = max(0, x), max(0, y)
            result = result[y:min(result.shape[0], y + height),
                            x:min(result.shape[1], x + width)]
            if result.size == 0:
                raise ValueError("Area crop berada di luar gambar atau berukuran kosong")
        rotation = rotation % 360
        if rotation == 90:
            result = cv2.rotate(result, cv2.ROTATE_90_CLOCKWISE)
        elif rotation == 180:
            result = cv2.rotate(result, cv2.ROTATE_180)
        elif rotation == 270:
            result = cv2.rotate(result, cv2.ROTATE_90_COUNTERCLOCKWISE)
        return result

    def export(
        self, image: np.ndarray, destination: str | Path, quality: int = 92,
        *, allow_external_destination: bool = False,
    ) -> Path:
        if allow_external_destination:
            target = Path(destination).expanduser().resolve(strict=False)
        else:
            target = SecurityGuard.validate_path(destination, self.workspace)
        if not target.suffix:
            target = target.with_suffix(".jpg")
        target.parent.mkdir(parents=True, exist_ok=True)
        suffix = target.suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
            raise ValueError(f"Format ekspor tidak didukung: {suffix}")
        if (
            not isinstance(image, np.ndarray)
            or image.ndim != 3
            or image.shape[0] == 0
            or image.shape[1] == 0
        ):
            raise ValueError("Gambar ekspor harus berupa array dengan dimensi non-kosong.")
        expected_channels = (3,) if suffix in {".jpg", ".jpeg"} else (3, 4)
        if image.shape[2] not in expected_channels:
            expected = "3 kanal BGR" if len(expected_channels) == 1 else "3 atau 4 kanal"
            raise ValueError(f"Gambar {suffix} harus memiliki {expected}.")
        if not np.issubdtype(image.dtype, np.number) or not np.isfinite(image).all():
            raise ValueError("Gambar ekspor harus berisi nilai numerik yang valid.")
        final_img = np.clip(image, 0, 255).astype(np.uint8)
        if suffix in (".jpg", ".jpeg"):
            encode_params = [cv2.IMWRITE_JPEG_QUALITY, quality]
        elif suffix == ".png":
            encode_params = [
                cv2.IMWRITE_PNG_COMPRESSION, round((100 - quality) * 9 / 100)
            ]
        else:
            encode_params = [cv2.IMWRITE_WEBP_QUALITY, quality]
        ok, encoded = cv2.imencode(suffix, final_img, encode_params)
        if not ok:
            raise OSError(f"Format ekspor tidak didukung: {suffix}")
        try:
            with target.open("wb") as file:
                file.write(encoded.tobytes())
            if not os.path.exists(target) or os.path.getsize(target) <= 0:
                raise OSError("File tidak ditemukan atau berukuran nol setelah ditulis.")
        except OSError as exc:
            raise OSError(f"Gagal menulis atau memverifikasi file ekspor {target}: {exc}") from exc
        return target

    @staticmethod
    def apply_text_watermark(image: np.ndarray, text: str, style: dict | None = None) -> np.ndarray:
        if not text:
            return image
        style = style or {}
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        base = Image.fromarray(rgb).convert("RGBA")
        layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        font_size = max(14, round(min(base.size) * float(style.get("scale", 0.035))))
        try:
            font = ImageFont.truetype(str(style.get("font", "arial.ttf")), font_size)
        except OSError:
            font = ImageFont.load_default()
        position = style.get("position", "bottom-right")
        horizontal, vertical = position.split("-")
        bounds = draw.textbbox((0, 0), text, font=font, stroke_width=1)
        text_width, text_height = bounds[2] - bounds[0], bounds[3] - bounds[1]
        margin = max(12, round(min(base.size) * 0.035))
        x = margin if horizontal == "left" else (
            (base.width - text_width) // 2 if horizontal == "center" else base.width - text_width - margin
        )
        y = margin if vertical == "top" else (
            (base.height - text_height) // 2 if vertical == "middle" else base.height - text_height - margin
        )
        color = tuple(style.get("color", (255, 255, 255)))
        opacity = max(0, min(255, int(style.get("opacity", 190))))
        draw.text((x, y), text, font=font, fill=(*color, opacity),
                  stroke_width=max(1, font_size // 18), stroke_fill=(5, 10, 20, opacity))
        angle = float(style.get("rotation", 0))
        if angle:
            layer = layer.rotate(angle, resample=Image.Resampling.BICUBIC)
            layer = layer.crop(((layer.width - base.width) // 2, (layer.height - base.height) // 2,
                                (layer.width + base.width) // 2, (layer.height + base.height) // 2))
        return cv2.cvtColor(np.asarray(Image.alpha_composite(base, layer).convert("RGB")), cv2.COLOR_RGB2BGR)

    def batch_export(self, paths: list[Path], destination: Path, quality: int = 88,
                    resize_width: int | None = None, watermark: str | None = None,
                    output_format: str = "jpg", logo_path: Path | None = None,
                    watermark_style: dict | None = None, resize_height: int | None = None,
                    strip_metadata: bool = True) -> list[Path]:
        output = SecurityGuard.validate_path(destination, self.workspace)
        output.mkdir(parents=True, exist_ok=True)
        extension = output_format.lower().lstrip(".")
        if extension not in {"jpg", "jpeg", "png", "webp"}:
            raise ValueError(f"Format ekspor tidak didukung: {output_format}")
        logo = None
        if logo_path:
            logo_bytes = SecurityGuard.read_image_bytes(logo_path, self.workspace)
            logo = cv2.imdecode(np.frombuffer(logo_bytes, np.uint8), cv2.IMREAD_UNCHANGED)
            if logo is None:
                raise ValueError(f"Logo tidak dapat didekode: {logo_path}")
            if logo.ndim == 2:
                logo = cv2.cvtColor(logo, cv2.COLOR_GRAY2BGR)
        results = []
        for path in paths:
            image = self.load(path)
            width = resize_width or 0
            height = resize_height or 0
            if width and height:
                target_size = (width, height)
            elif width:
                target_size = (width, max(1, round(image.shape[0] * width / image.shape[1])))
            elif height:
                target_size = (max(1, round(image.shape[1] * height / image.shape[0])), height)
            else:
                target_size = None
            if target_size and image.shape[1::-1] != target_size:
                image = cv2.resize(image, target_size, interpolation=cv2.INTER_AREA)
            if watermark:
                image = self.apply_text_watermark(image, watermark, watermark_style)
            if logo is not None:
                target_width = max(1, min(image.shape[1] // 5, logo.shape[1]))
                target_height = max(1, round(logo.shape[0] * target_width / logo.shape[1]))
                mark = cv2.resize(logo, (target_width, target_height), interpolation=cv2.INTER_AREA)
                y, x = image.shape[0] - target_height - 18, image.shape[1] - target_width - 18
                if y >= 0 and x >= 0:
                    region = image[y:y + target_height, x:x + target_width]
                    if mark.ndim == 3 and mark.shape[2] == 4:
                        alpha = mark[:, :, 3:4].astype(np.float32) / 255.0 * 0.55
                        mark_color = mark[:, :, :3].astype(np.float32)
                        image[y:y + target_height, x:x + target_width] = np.clip(
                            region.astype(np.float32) * (1 - alpha) + mark_color * alpha,
                            0, 255,
                        ).astype(np.uint8)
                    else:
                        image[y:y + target_height, x:x + target_width] = cv2.addWeighted(
                            region, 0.55, mark, 0.45, 0
                        )
            destination_path = output / f"{path.stem}.{extension}"
            exif_bytes = None
            if not strip_metadata:
                with Image.open(path) as original:
                    exif_bytes = original.info.get("exif")
            saved_path = self.export(image, destination_path, quality)
            if exif_bytes:
                with Image.open(saved_path) as exported:
                    save_options: dict[str, object] = {"exif": exif_bytes}
                    if extension in {"jpg", "jpeg", "webp"}:
                        save_options["quality"] = quality
                    exported.save(saved_path, **save_options)
                try:
                    with Image.open(saved_path) as exported:
                        exported.verify()
                    if not os.path.exists(saved_path) or os.path.getsize(saved_path) <= 0:
                        raise OSError("File tidak ditemukan atau berukuran nol.")
                except (OSError, ValueError) as exc:
                    raise OSError(
                        f"Gagal memverifikasi file ekspor setelah menulis metadata "
                        f"{saved_path}: {exc}"
                    ) from exc
            results.append(saved_path)
        return results
