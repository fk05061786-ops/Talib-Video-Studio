"""Bug 2 regression tests (core): playhead positions stay in range.

Scrubbing past the timeline end (or feeding invalid values) must never
produce astronomical positions: scrub conversion clamps to the end,
frame stepping clamps to the duration, and the core manager rejects
invalid values instead of storing them.
"""

import math
import unittest

from src.core.timecode import step_position
from src.core.timeline import TimelineItem, TimelineManager, TimelineTrack
from src.core.timeline_ops import scrub_position_ms


class TestScrubPositionBounds(unittest.TestCase):
    def test_scrub_clamps_to_timeline_end(self):
        # Mouse far past the end at minimum zoom scale (0.01 px/ms).
        self.assertEqual(scrub_position_ms(10**7, 0.01, fps=30, max_ms=12000), 12000)
        self.assertEqual(scrub_position_ms(10**7, 0.1, fps=30, max_ms=12000), 12000)

    def test_scrub_without_max_keeps_old_behavior(self):
        self.assertEqual(scrub_position_ms(500, 0.1, fps=30), 5000)
        self.assertEqual(scrub_position_ms(500, 0.1, fps=30, max_ms=0), 0)

    def test_scrub_negative_x_is_zero(self):
        self.assertEqual(scrub_position_ms(-100, 0.1, fps=30, max_ms=12000), 0)


class TestStepPositionBounds(unittest.TestCase):
    def test_step_forward_past_end_clamps(self):
        self.assertLessEqual(step_position(11967, 1, 30.0, 12000), 12000)
        self.assertLessEqual(step_position(12000, 25, 30.0, 12000), 12000)

    def test_step_backward_past_start_clamps(self):
        self.assertEqual(step_position(0, -1, 30.0, 12000), 0)
        self.assertEqual(step_position(10, -25, 30.0, 12000), 0)


class TestManagerPlayheadBounds(unittest.TestCase):
    def _manager(self):
        manager = TimelineManager()
        track = TimelineTrack(1, "V1", "video")
        track.items.append(
            TimelineItem(
                id="c1", clip_id="c1", name="a.mp4",
                start_ms=0, duration_ms=12000, track_index=1,
            )
        )
        manager.tracks.append(track)
        manager._update_total_duration()
        return manager

    def test_clamps_to_duration(self):
        manager = self._manager()
        manager.set_playhead(2147483647)
        self.assertEqual(manager.playhead_ms, 12000)

    def test_rejects_invalid(self):
        manager = self._manager()
        manager.set_playhead(5000)
        self.assertEqual(manager.playhead_ms, 5000)
        for bad in (-1, float("nan"), float("inf"), "x", None):
            manager.set_playhead(bad)
            self.assertEqual(manager.playhead_ms, 5000, f"value {bad!r}")
        self.assertTrue(math.isfinite(manager.playhead_ms))


if __name__ == "__main__":
    unittest.main()
