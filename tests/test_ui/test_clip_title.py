"""C2 tests: per-clip titles on the timeline.

Right-clicking a video clip offers "Set Clip Title..."; the text is
stored on the clip (``text_overlay`` + plain ``text_style``) so the
sequence renderer and preview engine draw it for that clip only, the
edit is undoable, and clearing the title removes it again.
"""

import os
import unittest

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestClipTitle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.panels.timeline import TimelinePanel

        self.panel = TimelinePanel()
        self.panel.resize(1400, 500)
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def _add_clip(self, track=0, start=0, duration=2000):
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

    def test_set_clip_title_stores_text_and_emits(self):
        item = self._add_clip()
        seen = []
        self.panel.clip_title_changed.connect(seen.append)
        self.panel.set_clip_title(item, "ONE")
        self.assertEqual(item.clip_data["text_overlay"], "ONE")
        self.assertEqual(item.clip_data["text_style"], {"text": "ONE"})
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].get("text_overlay"), "ONE")
        self.assertEqual(item._title_text(), "ONE")

    def test_clear_clip_title_removes_text(self):
        item = self._add_clip()
        self.panel.set_clip_title(item, "ONE")
        self.panel.set_clip_title(item, "   ")
        self.assertIsNone(item.clip_data["text_overlay"])
        self.assertIsNone(item.clip_data["text_style"])
        self.assertEqual(item._title_text(), "")

    def test_clip_title_edit_is_undoable(self):
        item = self._add_clip()
        self.panel.set_clip_title(item, "ONE")
        self.assertTrue(self.panel.can_undo())
        self.assertTrue(self.panel.undo())
        clips = self.panel.snapshot().clips
        self.assertEqual(len(clips), 1)
        self.assertFalse(clips[0].get("text_overlay"))


if __name__ == "__main__":
    unittest.main()
