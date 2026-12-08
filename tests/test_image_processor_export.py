import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from core.image_processor import ImageProcessor


class ImageProcessorExportTests(unittest.TestCase):
    def setUp(self):
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.processor = ImageProcessor(self.workspace)

    def tearDown(self):
        self._temporary_directory.cleanup()

    def test_float_image_is_clipped_encoded_and_extension_is_added(self):
        image = np.full((16, 16, 3), 120.5, dtype=np.float32)
        image[0, 0] = (-10, 128, 300)
        destination = self.workspace / "hasil foto"

        saved_path = self.processor.export(image, destination)

        self.assertEqual(saved_path, destination.with_suffix(".jpg"))
        self.assertTrue(saved_path.exists())
        self.assertGreater(saved_path.stat().st_size, 0)
        decoded = cv2.imdecode(
            np.frombuffer(saved_path.read_bytes(), np.uint8), cv2.IMREAD_COLOR
        )
        self.assertIsNotNone(decoded)
        self.assertEqual(decoded.dtype, np.uint8)
        self.assertEqual(decoded.shape, image.shape)

    def test_png_accepts_four_channel_images(self):
        image = np.full((12, 12, 4), 200, dtype=np.float32)
        destination = self.workspace / "alpha.png"

        saved_path = self.processor.export(image, destination)

        decoded = cv2.imdecode(
            np.frombuffer(saved_path.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED
        )
        self.assertIsNotNone(decoded)
        self.assertEqual(decoded.shape, image.shape)
        self.assertEqual(decoded.dtype, np.uint8)

    def test_rejects_empty_or_format_incompatible_arrays(self):
        with self.assertRaises(ValueError):
            self.processor.export(np.empty((0, 4, 3), dtype=np.uint8), self.workspace / "empty.jpg")
        with self.assertRaises(ValueError):
            self.processor.export(np.zeros((4, 4, 4), dtype=np.uint8), self.workspace / "bad.jpg")

    def test_external_destination_requires_explicit_opt_in(self):
        destination = self.root / "hasil.jpg"
        image = np.zeros((4, 4, 3), dtype=np.uint8)

        with self.assertRaises(PermissionError):
            self.processor.export(image, destination)

        saved_path = self.processor.export(
            image, destination, allow_external_destination=True
        )
        self.assertEqual(saved_path, destination)
        self.assertTrue(saved_path.is_file())

    def test_batch_export_creates_a_decodable_image(self):
        source = self.workspace / "foto.png"
        image = np.full((10, 10, 3), 90, dtype=np.uint8)
        ok, encoded = cv2.imencode(".png", image)
        self.assertTrue(ok)
        source.write_bytes(encoded.tobytes())

        paths = self.processor.batch_export(
            [source], self.workspace / "folder dengan spasi", output_format="png"
        )

        self.assertEqual(len(paths), 1)
        self.assertEqual(paths[0].suffix, ".png")
        self.assertIsNotNone(
            cv2.imdecode(
                np.frombuffer(paths[0].read_bytes(), np.uint8), cv2.IMREAD_COLOR
            )
        )


if __name__ == "__main__":
    unittest.main()
