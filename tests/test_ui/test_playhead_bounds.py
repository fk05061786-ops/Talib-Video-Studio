"""Bug 2 regression tests (UI): playhead/timecode/view stay in range.

Regression: scrubbing could drive the playhead to 2147483647 ms
(timecode 596:31:23:19), scrolling the view past all content so the
timeline looked empty and preview went black.
"""

import os
import unittest

try:
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestPlayheadBounds(unittest.TestCase):
    END_MS = 12000

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.panels.timeline import TimelinePanel

        self.panel = TimelinePanel()
        self.panel.resize(900, 500)
        self.panel.show()
        self.app.processEvents()
        clip = {
            "id": "c1", "name": "a.mp4", "path": "",
            "duration": self.END_MS, "in_point_ms": 0,
            "out_point_ms": self.END_MS, "speed": 1.0,
        }
        self.assertIsNotNone(self.panel.add_clip_to_timeline(clip, 1, 0))
        self.panel._set_zoom(6.0)
        self.app.processEvents()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def test_huge_position_clamps_to_end(self):
        self.panel.set_playhead(2147483647)
        self.assertEqual(self.panel.get_playhead(), self.END_MS)
        self.assertEqual(self.panel.timecode_lbl.text(), "00:00:12:00")

    def test_track_end_ms_appends_after_existing(self):
        # Import placement: a new clip appended at track_end_ms must not
        # collide with the clip already occupying the track (the old
        # always-at-0 import was silently rejected for clips 2+).
        self.assertEqual(self.panel.track_end_ms(1), self.END_MS)
        self.assertEqual(self.panel.track_end_ms(2), 0)
        clip = {
            "id": "c2", "name": "b.mp4", "path": "",
            "duration": 3000, "in_point_ms": 0,
            "out_point_ms": 3000, "speed": 1.0,
        }
        item = self.panel.add_clip_to_timeline(
            clip, 1, self.panel.track_end_ms(1)
        )
        self.assertIsNotNone(item)
        self.assertEqual(self.panel.track_end_ms(1), self.END_MS + 3000)
        self.assertEqual(self.panel.track_end_ms(2), 0)

    def test_invalid_positions_rejected(self):
        self.panel.set_playhead(5000)
        before = self.panel.get_playhead()
        self.assertEqual(before, 5000)
        for bad in (-1, float("nan"), float("inf"), "x", None):
            self.panel.set_playhead(bad)
            self.assertEqual(self.panel.get_playhead(), before, f"value {bad!r}")

    def test_empty_timeline_playhead_stays_zero(self):
        from src.ui.panels.timeline import TimelinePanel

        empty = TimelinePanel()
        empty.resize(900, 500)
        empty.show()
        self.app.processEvents()
        try:
            empty.set_playhead(5000)
            self.assertEqual(empty.get_playhead(), 0)
            self.assertEqual(empty.timecode_lbl.text(), "00:00:00:00")
        finally:
            empty.close()
            empty.deleteLater()
            self.app.processEvents()

    def test_scrub_feedback_loop_bounded(self):
        # Holding the mouse at the ruler's right edge while the view
        # scrolls (the reported runaway) must saturate at the end.
        view = self.panel.view
        widget_x = view.viewport().width() - 12
        for _ in range(100):
            sx = view.mapToScene(QPoint(widget_x, 10)).x()
            view._scrub_to(sx)
            self.app.processEvents()
            self.assertLessEqual(
                self.panel.get_playhead(), self.END_MS
            )
        # Saturated at (or one frame before) the end, never beyond it.
        self.assertGreaterEqual(self.panel.get_playhead(), self.END_MS - 500)

    def test_scroll_to_huge_ms_bounded_by_bar(self):
        bar = self.panel.view.horizontalScrollBar()
        self.panel.scroll_to_ms(10**12)
        self.assertGreater(bar.maximum(), 0)
        self.assertLessEqual(bar.value(), bar.maximum())


if __name__ == "__main__":
    unittest.main()
