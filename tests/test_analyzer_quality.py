import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from core.analyzer import CATEGORIES, PhotoAnalyzer


class PhotoAnalyzerQualityTests(unittest.TestCase):
    def setUp(self):
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.workspace = Path(self._temporary_directory.name)
        self.analyzer = PhotoAnalyzer(self.workspace)
        y_coords, x_coords = np.indices((640, 640))
        self.texture = (
            ((x_coords // 8 + y_coords // 8) % 2 * 100 + 70).astype(np.uint8)
        )

    def tearDown(self):
        self._temporary_directory.cleanup()

    def test_subject_roi_tracks_off_center_color_saliency(self):
        image = np.full((640, 640, 3), 110, dtype=np.uint8)
        cv2.rectangle(image, (385, 185), (500, 455), (25, 40, 220), -1)
        for y in range(205, 445, 24):
            cv2.line(image, (400, y), (485, y), (20, 20, 20), 3)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)

        left, _, right, _ = self.analyzer._subject_roi(gray, lab)

        self.assertGreater((left + right) / 2, 320)

    def analyze_image(self, name: str, image: np.ndarray):
        path = self.workspace / f"{name}.png"
        if not cv2.imwrite(str(path), image):
            self.fail(f"Could not write test image: {path.name}")
        return self.analyzer.analyze(path)

    def test_sharp_balanced_photo_can_be_good(self):
        image = cv2.cvtColor(self.texture, cv2.COLOR_GRAY2BGR)

        result = self.analyze_image("sharp", image)

        self.assertEqual(result.category, CATEGORIES[0])
        self.assertEqual(result.reasons, ["Tajam & Cahaya Seimbang"])

    def test_blurry_subject_is_rejected_even_with_sharp_background(self):
        image = self.texture.copy()
        image[160:480, 160:480] = cv2.GaussianBlur(
            image[160:480, 160:480], (31, 31), 0
        )

        result = self.analyze_image(
            "blurred-subject", cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        )

        self.assertNotEqual(result.category, CATEGORIES[0])
        self.assertIn("Subjek Blur", result.reasons)

    def test_directional_motion_blur_is_rejected(self):
        image = cv2.blur(self.texture, (21, 1))

        result = self.analyze_image(
            "motion-blur", cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        )

        self.assertNotEqual(result.category, CATEGORIES[0])
        self.assertIn("Motion Blur", result.reasons)

    def test_split_lighting_is_flagged(self):
        image = self.texture.copy()
        image[:, 320:] = np.clip(
            image[:, 320:].astype(np.int16) + 60, 0, 255
        ).astype(np.uint8)

        result = self.analyze_image(
            "split-lighting", cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        )

        self.assertNotEqual(result.category, CATEGORIES[0])
        self.assertIn("Arah Lampu / Cahaya Timpang", result.reasons)

    def test_strong_warm_color_cast_is_flagged(self):
        image = np.empty((640, 640, 3), dtype=np.uint8)
        image[:, :, 0] = (self.texture * 0.35).astype(np.uint8)
        image[:, :, 1] = (self.texture * 0.65).astype(np.uint8)
        image[:, :, 2] = self.texture

        result = self.analyze_image("warm-cast", image)

        self.assertNotEqual(result.category, CATEGORIES[0])
        self.assertTrue(
            any("White Balance Meleset" in reason for reason in result.reasons)
        )


if __name__ == "__main__":
    unittest.main()
