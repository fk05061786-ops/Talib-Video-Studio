"""M9.1 wave 4: Qt-free tests for thumbnail layout and source-crop math."""

import unittest

from src.core.timeline_ops import thumbnail_layout, thumbnail_source_rect


class TestThumbnailLayout(unittest.TestCase):
    def test_small_clip_gets_minimums(self):
        count, width = thumbnail_layout(100)
        self.assertEqual(count, 3)
        self.assertEqual(width, 96)

    def test_wide_clip_gets_more_thumbs(self):
        count, width = thumbnail_layout(800)
        self.assertEqual(count, 10)
        self.assertEqual(width, 96)
        count, width = thumbnail_layout(2000)
        self.assertEqual(count, 16)
        self.assertEqual(width, 125)

    def test_outputs_stay_bounded(self):
        for w in range(6, 4200, 50):
            count, width = thumbnail_layout(w)
            self.assertTrue(3 <= count <= 16, f"count {count} at w={w}")
            self.assertTrue(96 <= width <= 240, f"width {width} at w={w}")


class TestThumbnailSourceRect(unittest.TestCase):
    def test_matching_aspect_returns_full_frame(self):
        x, y, w, h = thumbnail_source_rect(160, 90, 80, 45)
        self.assertAlmostEqual(x, 0.0)
        self.assertAlmostEqual(y, 0.0)
        self.assertAlmostEqual(w, 160.0)
        self.assertAlmostEqual(h, 90.0)

    def test_wide_source_is_side_cropped(self):
        x, y, w, h = thumbnail_source_rect(160, 90, 40, 45)
        self.assertAlmostEqual(x, 40.0)
        self.assertAlmostEqual(y, 0.0)
        self.assertAlmostEqual(w, 80.0)
        self.assertAlmostEqual(h, 90.0)

    def test_tall_source_is_vertically_cropped(self):
        x, y, w, h = thumbnail_source_rect(90, 160, 160, 40)
        self.assertAlmostEqual(x, 0.0)
        self.assertAlmostEqual(y, 68.75)
        self.assertAlmostEqual(w, 90.0)
        self.assertAlmostEqual(h, 22.5)

    def test_degenerate_dims_return_full_frame(self):
        self.assertEqual(
            thumbnail_source_rect(160, 0, 80, 45), (0.0, 0.0, 160.0, 0.0)
        )


if __name__ == "__main__":
    unittest.main()
