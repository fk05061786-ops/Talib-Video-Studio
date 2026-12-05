"""Tests for continuous preview frame pacing."""

import unittest

from src.core.preview_pacing import FramePacer


class TestFramePacer(unittest.TestCase):
    def test_first_frame_emits_immediately(self):
        pacer = FramePacer(10)
        self.assertEqual(pacer.schedule(0.0), (0.0, False, 0))

    def test_on_time_frames_sleep_until_deadline(self):
        pacer = FramePacer(10)
        pacer.schedule(0.0)
        sleep, drop, index = pacer.schedule(0.02)
        self.assertFalse(drop)
        self.assertEqual(index, 1)
        self.assertAlmostEqual(sleep, 0.08, places=6)

    def test_late_frames_are_dropped_without_drifting(self):
        pacer = FramePacer(10, drop_after=2.0)
        pacer.schedule(0.0)
        sleep, drop, _ = pacer.schedule(0.02)
        self.assertFalse(drop)
        self.assertAlmostEqual(sleep, 0.08, places=6)
        sleep, drop, index = pacer.schedule(0.5)
        self.assertTrue(drop)
        self.assertEqual(index, 2)
        self.assertEqual(sleep, 0.0)
        sleep, drop, index = pacer.schedule(0.5)
        self.assertFalse(drop)
        self.assertEqual(index, 3)
        self.assertAlmostEqual(sleep, 0.1, places=6)

    def test_slow_decode_alternates_drop_and_display(self):
        pacer = FramePacer(10)
        pacer.schedule(0.0)
        results = [pacer.schedule(now) for now in (0.5, 1.0, 1.5, 2.0)]
        self.assertEqual([drop for _, drop, _ in results], [True, False, True, False])

    def test_index_counts_dropped_frames(self):
        pacer = FramePacer(10)
        indices = [pacer.schedule(0.0)[2], pacer.schedule(0.5)[2]]
        self.assertEqual(indices, [0, 1])


if __name__ == "__main__":
    unittest.main()
