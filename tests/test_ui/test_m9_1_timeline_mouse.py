"""M9.1 wave 1: QTest mouse-event tests for timeline scrubbing and clip edits.

These require PySide6 and run against an offscreen Qt platform. They are
skipped automatically when PySide6 is missing.
"""

import os
import unittest

try:
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QPixmap
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestTimelineMouseInteraction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.panels.timeline import (
            RULER_HEIGHT,
            TimelinePanel,
        )

        self.ruler_height = RULER_HEIGHT
        self.panel = TimelinePanel()
        self.panel.resize(1400, 500)
        self.panel.show()
        self.app.processEvents()
        self.view = self.panel.view

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def _scene_pos(self, x, y):
        return self.view.mapFromScene(QPointF(float(x), float(y)))

    def _add_clip(self, track, start, duration=2000):
        clip = {
            "id": f"clip_{track}_{start}",
            "name": "a.mp4",
            "path": "",
            "duration": duration,
            "in_point_ms": 0,
            "out_point_ms": duration,
            "speed": 1.0,
        }
        item = self.panel.add_clip_to_timeline(clip, track, start)
        self.assertIsNotNone(item)
        return item

    def test_ruler_drag_scrubs_playhead(self):
        # Bug 2: the playhead is clamped to [0, timeline_end], so the
        # scrub range needs content past the drag target (6500 ms).
        self._add_clip(0, 0, duration=12000)
        seen = []
        self.panel.playhead_moved.connect(seen.append)
        mid_ruler = self.ruler_height / 2.0
        QTest.mousePress(
            self.view.viewport(),
            Qt.LeftButton,
            Qt.NoModifier,
            self._scene_pos(200, mid_ruler),
        )
        self.assertTrue(self.view._scrubbing)
        self.app.processEvents()
        QTest.mouseMove(
            self.view.viewport(), self._scene_pos(500, mid_ruler)
        )
        self.app.processEvents()
        QTest.mouseMove(
            self.view.viewport(), self._scene_pos(650, mid_ruler)
        )
        self.app.processEvents()
        QTest.mouseRelease(
            self.view.viewport(),
            Qt.LeftButton,
            Qt.NoModifier,
            self._scene_pos(650, mid_ruler),
        )
        self.app.processEvents()
        self.assertFalse(self.view._scrubbing)
        self.assertTrue(seen, "playhead_moved was not emitted")
        self.assertLess(seen[0], seen[-1], "scrub did not move forward")
        self.assertLessEqual(abs(self.panel.get_playhead() - 6500), 34)

    def test_clip_press_selects_without_seeking(self):
        from src.ui.panels.timeline import LANE_TOP_OFFSET

        item = self._add_clip(0, 0)
        self.panel.set_playhead(0)
        selected = []
        self.panel.clip_selected.connect(
            lambda data: selected.append(data.get("id"))
        )
        QTest.mouseClick(
            self.view.viewport(),
            Qt.LeftButton,
            Qt.NoModifier,
            self._scene_pos(50, LANE_TOP_OFFSET + 10),
        )
        self.app.processEvents()
        self.assertTrue(item.isSelected())
        self.assertEqual(selected, [item.clip_data["id"]])
        self.assertEqual(self.panel.get_playhead(), 0)

    def test_clip_drag_moves_and_emits(self):
        from src.ui.panels.timeline import LANE_TOP_OFFSET, TRACK_HEIGHT

        item = self._add_clip(1, 1000)
        moved = []
        self.panel.clip_moved.connect(
            lambda data, _track, start: moved.append(start)
        )
        lane_y = LANE_TOP_OFFSET + TRACK_HEIGHT + 20
        QTest.mousePress(
            self.view.viewport(),
            Qt.LeftButton,
            Qt.NoModifier,
            self._scene_pos(200, lane_y),
        )
        self.assertTrue(item.isSelected())
        QTest.mouseMove(
            self.view.viewport(), self._scene_pos(500, lane_y)
        )
        self.app.processEvents()
        QTest.mouseRelease(
            self.view.viewport(),
            Qt.LeftButton,
            Qt.NoModifier,
            self._scene_pos(500, lane_y),
        )
        self.app.processEvents()
        self.assertTrue(moved, "clip_moved was not emitted")
        self.assertEqual(moved[-1], 4000)
        self.assertEqual(item.clip_data["start"], 4000)

    def test_clip_edge_drag_trims(self):
        from src.ui.panels.timeline import LANE_TOP_OFFSET, TRACK_HEIGHT

        item = self._add_clip(1, 1000, duration=2000)
        trimmed = []
        self.panel.clip_trimmed.connect(
            lambda data, start, end: trimmed.append((start, end))
        )
        lane_y = LANE_TOP_OFFSET + TRACK_HEIGHT + 20
        QTest.mousePress(
            self.view.viewport(),
            Qt.LeftButton,
            Qt.NoModifier,
            self._scene_pos(297, lane_y),
        )
        QTest.mouseMove(
            self.view.viewport(), self._scene_pos(397, lane_y)
        )
        self.app.processEvents()
        QTest.mouseRelease(
            self.view.viewport(),
            Qt.LeftButton,
            Qt.NoModifier,
            self._scene_pos(397, lane_y),
        )
        self.app.processEvents()
        self.assertTrue(trimmed, "clip_trimmed was not emitted")
        self.assertEqual(item.clip_data["duration"], 3000)

    def test_undo_retires_old_items_before_deleting_them(self):
        item = self._add_clip(1, 1000, duration=2000)
        self.assertIn(item, self.panel._clips)
        self.assertTrue(self.panel.undo())
        # The old item leaves the scene at once, but its C++ object must
        # stay alive until the next event-loop turn: deleting it inside
        # key-event dispatch (Ctrl+Z undo) aborts natively on Windows.
        self.assertNotIn(item, self.panel._clips)
        self.assertNotIn(item, self.panel.scene.items())
        self.assertIn(item, self.panel._retired_items)
        self.panel._delete_retired_items()
        self.assertEqual(self.panel._retired_items, [])

    def test_clip_top_stays_below_ruler_band(self):
        from src.ui.panels.timeline import LANE_TOP_OFFSET, VisualClipItem

        item = self._add_clip(0, 0)
        self.assertIsInstance(item, VisualClipItem)
        self.assertGreaterEqual(item.scenePos().y(), LANE_TOP_OFFSET)
        self.assertGreater(item.scenePos().y(), self.ruler_height)

    def test_xfade_on_adjacent_clips_creates_overlap(self) -> None:
        """GUI edits reject overlaps, so Xfade must create the overlap itself."""
        first = self._add_clip(1, 0, duration=8000)
        self._add_clip(1, 8000, duration=8000)
        self.panel.select_clips([first.clip_data["id"]])
        self.app.processEvents()

        # Go through the real button: clicked() must not leak its `checked`
        # bool into add_transition_from_selection's max_duration_ms.
        QTest.mouseClick(self.panel._xfade_btn, Qt.LeftButton)
        self.app.processEvents()

        transitions = self.panel.get_transitions()
        self.assertEqual(len(transitions), 1)
        self.assertEqual(transitions[0]["duration_ms"], 500)
        starts = {c["id"]: c["start"] for c in self.panel.snapshot().clips}
        self.assertEqual(starts[first.clip_data["id"]], 0)
        second_start = [s for cid, s in starts.items() if cid != first.clip_data["id"]][0]
        self.assertEqual(second_start, 7500)  # shifted left to overlap 500 ms

        # One undo restores adjacency and removes the transition.
        self.assertTrue(self.panel.undo())
        self.app.processEvents()
        self.assertEqual(self.panel.get_transitions(), [])
        starts = {c["id"]: c["start"] for c in self.panel.snapshot().clips}
        self.assertEqual(sorted(starts.values()), [0, 8000])

    def test_ruler_renders_without_crash(self):
        from PySide6.QtGui import QPainter

        self._add_clip(0, 0)
        pixmap = QPixmap(self.view.size())
        painter = QPainter(pixmap)
        self.view.render(painter)
        painter.end()
        self.assertFalse(pixmap.isNull())


if __name__ == "__main__":
    unittest.main()
