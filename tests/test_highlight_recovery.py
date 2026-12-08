import unittest

import cv2
import numpy as np

from core.ai_enhancer import recover_highlights_selective


class SelectiveHighlightRecoveryTests(unittest.TestCase):
    def test_preserves_shadows_and_midtones_and_compresses_highlights(self):
        image = np.full((96, 96, 3), 100, dtype=np.uint8)
        values = np.linspace(190, 255, 56).astype(np.uint8)
        for offset, value in enumerate(values):
            image[20:76, 20 + offset] = value
        original = image.copy()
        original_lightness = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)[:, :, 0]

        result = recover_highlights_selective(image)
        result_lightness = cv2.cvtColor(result, cv2.COLOR_BGR2LAB)[:, :, 0]

        low_midtones = original_lightness <= 165
        self.assertTrue(np.array_equal(result[low_midtones], image[low_midtones]))
        self.assertLess(float(np.mean(result_lightness[25:71, 25:71])),
                        float(np.mean(original_lightness[25:71, 25:71])))
        self.assertGreater(float(np.std(result_lightness[30:66, 30:66])), 0)
        self.assertTrue(np.array_equal(image, original))

    def test_recovers_some_chroma_in_washed_out_highlights(self):
        image = np.full((96, 96, 3), 100, dtype=np.uint8)
        image[20:76, 20:76] = (210, 235, 245)
        original_lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
        result = recover_highlights_selective(image)
        result_lab = cv2.cvtColor(result, cv2.COLOR_BGR2LAB)
        center = (48, 48)
        original_chroma = np.linalg.norm(
            original_lab[center].astype(np.float32)[1:] - 128
        )
        recovered_chroma = np.linalg.norm(
            result_lab[center].astype(np.float32)[1:] - 128
        )

        self.assertGreater(recovered_chroma, original_chroma)

    def test_white_highlights_recover_to_the_soft_knee_range(self):
        image = np.full((32, 32, 3), 255, dtype=np.uint8)

        result = recover_highlights_selective(image)
        recovered_lightness = cv2.cvtColor(result, cv2.COLOR_BGR2LAB)[:, :, 0]

        self.assertTrue(np.all((recovered_lightness >= 209) & (recovered_lightness <= 211)))

    def test_large_image_has_no_tile_boundary_seam(self):
        image = np.full((64, 1024, 3), 100, dtype=np.uint8)
        ramp = np.linspace(160, 255, 65).astype(np.uint8)
        image[:, 480:545] = ramp[None, :, None]

        result = recover_highlights_selective(image)
        recovered_lightness = cv2.cvtColor(result, cv2.COLOR_BGR2LAB)[:, :, 0]
        seam_delta = abs(
            int(recovered_lightness[32, 511]) - int(recovered_lightness[32, 512])
        )

        self.assertLessEqual(seam_delta, 2)

    def test_rejects_non_bgr_uint8_inputs(self):
        with self.assertRaises(ValueError):
            recover_highlights_selective(np.zeros((10, 10), dtype=np.uint8))


if __name__ == "__main__":
    unittest.main()
