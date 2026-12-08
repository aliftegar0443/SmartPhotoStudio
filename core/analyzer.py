"""Photo quality scoring and perceptual duplicate detection."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import imagehash
import numpy as np
from PIL import Image
import io

from .security_guard import SecurityGuard

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
CATEGORIES = ("01_Bagus", "02_Bisa_Diselamatkan", "03_Rusak_Parah")


@dataclass
class PhotoAnalysis:
    path: Path
    category: str
    reasons: list[str]
    sharpness: float
    brightness: float
    contrast: float
    noise: float
    phash: str
    score: float = 0.0
    tenengrad: float = 0.0
    shadow_clipping: float = 0.0
    highlight_clipping: float = 0.0


class PhotoAnalyzer:
    def __init__(self, workspace: str | Path, blur_threshold: float = 85.0):
        self.workspace = Path(workspace).resolve(strict=True)
        self.blur_threshold = max(1.0, float(blur_threshold))

    def _subject_roi(
        self, gray: np.ndarray, lab: np.ndarray
    ) -> tuple[int, int, int, int]:
        height, width = gray.shape
        crop_width = max(1, round(width * 0.55))
        crop_height = max(1, round(height * 0.55))
        crop_left = max(0, (width - crop_width) // 2)
        crop_top = max(0, (height - crop_height) // 2)
        crop_right = min(width, crop_left + crop_width)
        crop_bottom = min(height, crop_top + crop_height)
        center_gray = gray[crop_top:crop_bottom, crop_left:crop_right]
        center_lab = lab[crop_top:crop_bottom, crop_left:crop_right]

        edge_map = cv2.Canny(center_gray, 50, 150)
        edge_map = cv2.bitwise_or(
            edge_map, cv2.Canny(center_lab[:, :, 1], 35, 105)
        )
        edge_map = cv2.bitwise_or(
            edge_map, cv2.Canny(center_lab[:, :, 2], 35, 105)
        )
        close_kernel = np.ones((5, 5), dtype=np.uint8)
        saliency_edges = cv2.morphologyEx(
            edge_map, cv2.MORPH_CLOSE, close_kernel, iterations=2
        )
        saliency_edges = cv2.dilate(
            saliency_edges, np.ones((3, 3), dtype=np.uint8), iterations=1
        )
        contours, _ = cv2.findContours(
            saliency_edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )

        center_area = max(1, center_gray.size)
        best_box = None
        best_score = 0.0
        center_height, center_width = center_gray.shape
        for contour in contours:
            x, y, box_width, box_height = cv2.boundingRect(contour)
            box_area = box_width * box_height
            if (
                box_width < 16
                or box_height < 16
                or box_area < center_area * 0.025
                or box_area > center_area * 0.9
            ):
                continue

            edge_density = float(
                np.count_nonzero(edge_map[y:y + box_height, x:x + box_width])
                / box_area
            )
            if edge_density < 0.02:
                continue
            box_center_x = x + box_width / 2
            box_center_y = y + box_height / 2
            distance_x = (box_center_x - center_width / 2) / max(center_width / 2, 1)
            distance_y = (box_center_y - center_height / 2) / max(center_height / 2, 1)
            distance = min(1.0, float(np.hypot(distance_x, distance_y) / np.sqrt(2)))
            center_weight = 1.0 - 0.35 * distance
            detail_weight = 0.7 + 0.3 * min(1.0, edge_density * 5)
            score = box_area * center_weight * detail_weight
            if score > best_score:
                best_score = score
                best_box = (x, y, box_width, box_height)

        if best_box is None:
            return crop_left, crop_top, crop_right, crop_bottom

        x, y, box_width, box_height = best_box
        pad_x = round(box_width * 0.2)
        pad_y = round(box_height * 0.2)
        left = max(crop_left, crop_left + x - pad_x)
        top = max(crop_top, crop_top + y - pad_y)
        right = min(crop_right, crop_left + x + box_width + pad_x)
        bottom = min(crop_bottom, crop_top + y + box_height + pad_y)
        return left, top, right, bottom

    def analyze(self, path: str | Path) -> PhotoAnalysis:
        safe_path = SecurityGuard.validate_image(path, self.workspace)
        raw = SecurityGuard.read_image_bytes(safe_path, self.workspace)
        image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"OpenCV tidak dapat mendekode gambar: {safe_path.name}")

        # Bound every per-pixel quality metric and saliency search to a fast working image.
        height, width = image.shape[:2]
        scale = min(1.0, 640 / max(height, width))
        if scale < 1:
            image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
        lightness_plane = lab[:, :, 0]
        left, top, right, bottom = self._subject_roi(gray, lab)
        focus_pad_x = round((right - left) * 0.05)
        focus_pad_y = round((bottom - top) * 0.05)
        focus_left = min(right - 1, left + focus_pad_x)
        focus_top = min(bottom - 1, top + focus_pad_y)
        focus_right = max(focus_left + 1, right - focus_pad_x)
        focus_bottom = max(focus_top + 1, bottom - focus_pad_y)
        laplacian_map = cv2.Laplacian(gray, cv2.CV_32F)
        sobel_x = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        sobel_y = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        gradient_magnitude = cv2.magnitude(sobel_x, sobel_y)
        subject_laplacian = float(
            np.var(laplacian_map[focus_top:focus_bottom, focus_left:focus_right])
        )
        subject_tenengrad = float(
            np.mean(gradient_magnitude[focus_top:focus_bottom, focus_left:focus_right])
        )
        subject_sobel_x = float(
            np.mean(np.abs(sobel_x[focus_top:focus_bottom, focus_left:focus_right]))
        )
        subject_sobel_y = float(
            np.mean(np.abs(sobel_y[focus_top:focus_bottom, focus_left:focus_right]))
        )
        background_mask = np.ones(gray.shape, dtype=bool)
        background_mask[top:bottom, left:right] = False
        if np.count_nonzero(background_mask) >= 9:
            background_laplacian = float(np.var(laplacian_map[background_mask]))
            background_tenengrad = float(np.mean(gradient_magnitude[background_mask]))
        else:
            background_laplacian = subject_laplacian
            background_tenengrad = subject_tenengrad

        value_histogram = cv2.calcHist([hsv], [2], None, [256], [0, 256]).ravel()
        lightness_histogram = cv2.calcHist([lightness_plane], [0], None, [256], [0, 256]).ravel()
        levels = np.arange(256, dtype=np.float32)
        brightness = float(np.dot(value_histogram, levels) / max(value_histogram.sum(), 1))
        mean_lightness = float(np.dot(lightness_histogram, levels) /
                               max(lightness_histogram.sum(), 1))
        contrast = float(np.sqrt(np.dot(lightness_histogram, (levels - mean_lightness) ** 2) /
                                 max(lightness_histogram.sum(), 1)))
        pixels = max(1, lightness_plane.size)
        shadow_clipping = float(np.count_nonzero(lightness_plane <= 4) * 100 / pixels)
        highlight_clipping = float(np.count_nonzero(lightness_plane >= 251) * 100 / pixels)
        residual = cv2.absdiff(gray, cv2.GaussianBlur(gray, (3, 3), 0))
        noise = float(np.mean(residual))

        blur_limit = max(self.blur_threshold, 1)
        laplacian_score = min(
            100.0, subject_laplacian / (blur_limit * 2.5) * 100
        )
        gradient_limit = max(10.0, np.sqrt(blur_limit) * 3.0)
        gradient_score = min(100.0, subject_tenengrad / gradient_limit * 100)
        sharp_score = 0.58 * laplacian_score + 0.42 * gradient_score
        background_sharp_score = 0.58 * min(
            100.0, background_laplacian / (blur_limit * 2.5) * 100
        ) + 0.42 * min(100.0, background_tenengrad / gradient_limit * 100)
        subject_background_ratio = subject_tenengrad / max(background_tenengrad, 1.0)
        axis_ratio = max(subject_sobel_x, subject_sobel_y) / max(
            min(subject_sobel_x, subject_sobel_y), 1.0
        )
        directional_motion = (
            (
                axis_ratio >= 1.3
                and subject_laplacian < blur_limit * 3.0
                and sharp_score < 75
            )
            or (
                axis_ratio >= 4.0
                and subject_tenengrad < gradient_limit * 1.5
            )
        )
        background_dominates = (
            subject_background_ratio < 0.42
            and background_sharp_score >= 65
            and sharp_score < 72
        )
        low_focus_detail = (
            subject_laplacian < blur_limit * 1.5
            and subject_tenengrad < gradient_limit * 1.5
        )
        subject_blur = (
            sharp_score < 58
            or directional_motion
            or low_focus_detail
            or background_dominates
        )
        severe_blur = sharp_score < 26 or (
            directional_motion and sharp_score < 40
        )

        zones = [
            float(np.mean(zone))
            for row in np.array_split(lightness_plane, 3, axis=0)
            for zone in np.array_split(row, 3, axis=1)
            if zone.size
        ]
        zone_range = max(zones) - min(zones) if zones else 0.0
        middle_x, middle_y = width // 2, height // 2
        left_mean = float(np.mean(lightness_plane[:, :max(1, middle_x)]))
        right_mean = float(np.mean(lightness_plane[:, middle_x:])) if middle_x < width else left_mean
        top_mean = float(np.mean(lightness_plane[:max(1, middle_y), :]))
        bottom_mean = (
            float(np.mean(lightness_plane[middle_y:, :])) if middle_y < height else top_mean
        )
        side_difference = max(
            abs(left_mean - right_mean), abs(top_mean - bottom_mean)
        )
        dark_fraction = float(np.mean(lightness_plane < 35))
        bright_fraction = float(np.mean(lightness_plane > 210))
        dark_bright_ratio = dark_fraction / max(bright_fraction, 0.01)
        subject_lightness = float(
            np.mean(lightness_plane[focus_top:focus_bottom, focus_left:focus_right])
        )
        if np.count_nonzero(background_mask) >= 9:
            background_lightness = float(np.mean(lightness_plane[background_mask]))
        else:
            background_lightness = subject_lightness
        backlit = (
            subject_lightness < 65
            and background_lightness > 145
            and background_lightness - subject_lightness > 70
            and dark_fraction > 0.08
        )
        harsh_shadow = (
            zone_range > 38
            and dark_fraction > 0.14
            and bright_fraction > 0.04
            and dark_bright_ratio > 1.8
        )
        uneven_lighting = (
            (zone_range > 52 and side_difference > 30)
            or harsh_shadow
            or backlit
        )
        severe_lighting = (
            (backlit and dark_fraction > 0.25)
            or (
                zone_range > 88
                and dark_fraction > 0.28
                and bright_fraction > 0.05
            )
        )
        lighting_score = max(
            0.0, 100.0 - zone_range * 0.72 - side_difference * 0.38
        )

        saturation = hsv[:, :, 1]
        neutral_mask = (
            (saturation < 55)
            & (lightness_plane > 24)
            & (lightness_plane < 246)
        )
        neutral_count = int(np.count_nonzero(neutral_mask))
        use_neutral_sample = neutral_count >= max(64, int(pixels * 0.03))
        sample_a = lab[:, :, 1][neutral_mask] if use_neutral_sample else lab[:, :, 1].ravel()
        sample_b = lab[:, :, 2][neutral_mask] if use_neutral_sample else lab[:, :, 2].ravel()
        mean_a = float(np.mean(sample_a))
        mean_b = float(np.mean(sample_b))
        a_shift, b_shift = mean_a - 128.0, mean_b - 128.0
        cast_distance = float(np.hypot(a_shift, b_shift))
        extreme_color_fraction = float(np.mean(
            (np.abs(sample_a.astype(np.float32) - 128) > 35)
            | (np.abs(sample_b.astype(np.float32) - 128) > 35)
        ))
        color_cast = (
            cast_distance > 30
            or (cast_distance > 22 and extreme_color_fraction > 0.30)
        )
        color_score = max(
            0.0, 100.0 - cast_distance * 1.65 - extreme_color_fraction * 20
        )

        shadow_score = max(0.0, 100 - shadow_clipping * 7.0)
        highlight_score = max(0.0, 100 - highlight_clipping * 7.0)
        exposure_score = min(shadow_score, highlight_score)
        if 62 <= brightness <= 225:
            exposure_score = min(100.0, exposure_score + 8)
        elif brightness < 62:
            exposure_score = max(12.0, exposure_score - min(45, (62 - brightness) * 0.7))
        else:
            exposure_score = max(12.0, exposure_score - min(45, (brightness - 225) * 0.8))
        contrast_score = min(100.0, max(0.0, contrast / 48 * 100))
        noise_score = max(0.0, 100 - max(0.0, noise - 3) * 4.5)
        score = (
            0.36 * sharp_score
            + 0.20 * exposure_score
            + 0.17 * lighting_score
            + 0.15 * color_score
            + 0.07 * contrast_score
            + 0.05 * noise_score
        )

        reasons: list[str] = []
        if directional_motion:
            reasons.append("Motion Blur")
        elif subject_blur:
            reasons.append("Subjek Blur")
        if uneven_lighting:
            reasons.append("Arah Lampu / Cahaya Timpang")
        if color_cast:
            if abs(b_shift) >= abs(a_shift):
                cast_name = "Kuning" if b_shift > 0 else "Biru"
            else:
                cast_name = "Magenta" if a_shift > 0 else "Hijau"
            reasons.append(
                f"Warna Lampu / White Balance Meleset ({cast_name}/cast)"
            )
        if brightness < 62 and shadow_clipping > 0.5:
            reasons.append("terlalu gelap")
        elif brightness > 235 and highlight_clipping > 0.5:
            reasons.append("terlalu terang")
        if highlight_clipping > 3:
            reasons.append("highlight clipping")
        if shadow_clipping > 3:
            reasons.append("shadow clipping")
        if contrast < 20:
            reasons.append("kontras rendah/kusam")
        if noise > 15:
            reasons.append("noise tinggi")

        clipped_exposure = (
            (shadow_clipping > 35 and brightness < 45)
            or (highlight_clipping > 35 and brightness > 225)
        )
        severe = score < 25 or severe_blur or severe_lighting or clipped_exposure
        good = (
            score >= 72
            and sharp_score >= 58
            and not subject_blur
            and not uneven_lighting
            and not color_cast
            and shadow_clipping < 8
            and highlight_clipping < 8
        )
        category = CATEGORIES[0] if good else (CATEGORIES[2] if severe else CATEGORIES[1])
        if good:
            reasons = ["Tajam & Cahaya Seimbang"]
        elif not reasons:
            reasons.append("Kualitas foto perlu diperiksa")
        with Image.open(io.BytesIO(raw)) as pil_image:
            digest = str(imagehash.phash(pil_image.convert("RGB").resize((256, 256))))
        return PhotoAnalysis(safe_path, category, reasons or ["kualitas foto baik"],
                             subject_laplacian, brightness, contrast, noise, digest, score,
                             subject_tenengrad, shadow_clipping, highlight_clipping)

    def scan(self, folder: str | Path):
        root = SecurityGuard.validate_path(folder, self.workspace)
        if not root.is_dir():
            raise NotADirectoryError(root)
        for path in root.rglob("*"):
            try:
                safe_path = SecurityGuard.validate_path(path, self.workspace)
                relative_parts = safe_path.relative_to(root).parts
                if "_delete" in relative_parts or not safe_path.is_file():
                    continue
                if safe_path.suffix.lower() in IMAGE_SUFFIXES:
                    yield self.analyze(safe_path)
            except (OSError, ValueError, PermissionError) as exc:
                yield exc

    @staticmethod
    def rank_duplicate_group(group: list[PhotoAnalysis]) -> list[PhotoAnalysis]:
        """Put the sharpest, highest-scoring image first for keep/delete workflows."""
        return sorted(
            group,
            key=lambda item: (item.sharpness, item.tenengrad, item.score),
            reverse=True,
        )

    def find_duplicates(self, folder: str | Path, max_distance: int = 6):
        analyzed = [item for item in self.scan(folder) if isinstance(item, PhotoAnalysis)]
        groups: list[list[PhotoAnalysis]] = []
        for item in analyzed:
            item_hash = imagehash.hex_to_hash(item.phash)
            for group in groups:
                if item_hash - imagehash.hex_to_hash(group[0].phash) <= max_distance:
                    group.append(item)
                    break
            else:
                groups.append([item])
        return [
            self.rank_duplicate_group(group)
            for group in groups if len(group) > 1
        ]
