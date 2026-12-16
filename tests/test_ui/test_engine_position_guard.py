"""A3 regression tests: stale preview-engine seek echoes must not yank
the playhead backwards.

Seeks issued while the monitor media player drives playback (Space
shortcut) complete asynchronously in the preview engine. When such a
seek finishes after playback was paused, its position echo is behind
the current playhead; MainWindow._on_engine_position must ignore it.
While the engine itself is playing, its positions are authoritative.
"""

import os
import unittest

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestEnginePositionGuard(unittest.TestCase):
    END_MS = 12000

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.main_window import MainWindow

        self.window = MainWindow(config={})
        self.window.show()
        self.app.processEvents()
        clip = {
            "id": "c1", "name": "a.mp4", "path": "",
            "duration": self.END_MS, "in_point_ms": 0,
            "out_point_ms": self.END_MS, "speed": 1.0,
        }
        self.assertIsNotNone(
            self.window._timeline_panel.add_clip_to_timeline(clip, 1, 0)
        )
        self.window._timeline_panel.set_playhead(9000)
        self.app.processEvents()

    def tearDown(self):
        self.window._dirty = False
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_stale_echo_behind_playhead_is_ignored_when_not_playing(self):
        window = self.window
        self.assertEqual(window._timeline_panel.get_playhead(), 9000)
        self.assertFalse(window._preview_engine.is_playing)
        window._on_engine_position(800)
        self.assertEqual(window._timeline_panel.get_playhead(), 9000)

    def test_forward_and_equal_positions_apply(self):
        window = self.window
        window._on_engine_position(9000)
        self.assertEqual(window._timeline_panel.get_playhead(), 9000)
        window._on_engine_position(10000)
        self.assertEqual(window._timeline_panel.get_playhead(), 10000)

    def test_position_behind_applies_while_engine_is_playing(self):
        window = self.window
        engine = window._preview_engine
        engine._playing = True
        try:
            window._on_engine_position(800)
        finally:
            engine._playing = False
        self.assertEqual(window._timeline_panel.get_playhead(), 800)


if __name__ == "__main__":
    unittest.main()
