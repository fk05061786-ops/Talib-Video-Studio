"""M9.1 wave 1: Qt-free unit tests for timeline press routing and scrubbing."""

import unittest

from src.core.timeline_ops import (
    clip_scene_y,
    quantize_to_frame,
    resolve_press_action,
    scrub_position_ms,
    track_from_y,
)


class TestResolvePressAction(unittest.TestCase):
    def test_clip_under_cursor_wins_outside_ruler(self):
        self.assertEqual(resolve_press_action(60, True, 30), "clip")
        self.assertEqual(resolve_press_action(31, True, 30), "clip")

    def test_ruler_band_scrubs_even_over_clips(self):
        self.assertEqual(resolve_press_action(15, True, 30), "seek")
        self.assertEqual(resolve_press_action(15, False, 30), "seek")

    def test_empty_lane_scrubs(self):
        self.assertEqual(resolve_press_action(200, False, 30), "seek")


class TestClipSceneY(unittest.TestCase):
    def test_clips_start_below_ruler_band(self):
        self.assertEqual(clip_scene_y(0, 80, 35), 35)
        self.assertGreater(clip_scene_y(0, 80, 35), 30)

    def test_track_rows_stack(self):
        self.assertEqual(clip_scene_y(3, 80, 35), 275)

    def test_round_trip_with_track_from_y(self):
        for track in range(4):
            y = clip_scene_y(track, 80, 35) + 30
            self.assertEqual(track_from_y(y, 4, top_offset=35), track)


class TestScrubPosition(unittest.TestCase):
    def test_frame_quantized_position(self):
        self.assertEqual(scrub_position_ms(500, 0.1, fps=30), 5000)
        self.assertEqual(
            scrub_position_ms(517, 0.1, fps=30), quantize_to_frame(5170, 30)
        )
        self.assertEqual(scrub_position_ms(517, 0.1, fps=30), 5167)

    def test_snap_to_nearest_point_within_threshold(self):
        self.assertEqual(scrub_position_ms(498, 0.1, [5000], 40, 30), 5000)
        self.assertEqual(scrub_position_ms(470, 0.1, [5000], 40, 30), 4700)

    def test_zero_threshold_skips_snapping(self):
        self.assertEqual(scrub_position_ms(498, 0.1, [5000], 0, 30), 4967)

    def test_invalid_scale_returns_zero(self):
        self.assertEqual(scrub_position_ms(500, 0, fps=30), 0)


if __name__ == "__main__":
    unittest.main()
