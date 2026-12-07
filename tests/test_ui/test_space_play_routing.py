"""A5 regression tests: Space must drive the same clock as the Play button.

Space used to toggle only the Source Monitor's QMediaPlayer. Its
positionChanged advanced the timeline playhead through
``set_playhead(emit=False)``, so no PreviewEngine seek was issued and
the Program Monitor picture froze while the timecode ran. The Play
button works because VideoPlayerWidget routes to the PreviewEngine
while the preview surface is active. MainWindow._shortcut_play_pause
must route Space down that same path (engine playing -> pause,
source monitor playing -> its own toggle, preview surface active ->
Play-button toggle, otherwise source fallback).
"""

import os
import unittest

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestSpacePlayRouting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.main_window import MainWindow

        self.window = MainWindow(config={})
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window._dirty = False
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def _stub_engine(self):
        calls = []
        engine = self.window._preview_engine
        engine.play = lambda: calls.append("play")
        engine.pause = lambda: calls.append("pause")
        return calls

    def _stub_monitor(self, playing=False):
        calls = []
        monitor = self.window._monitor_panel
        monitor.is_playing = lambda: playing
        monitor.play_pause = lambda: calls.append("play_pause")
        monitor.pause_all = lambda: calls.append("pause_all")
        return calls

    def test_space_starts_engine_when_preview_active(self):
        engine_calls = self._stub_engine()
        monitor_calls = self._stub_monitor(playing=False)
        self.window._video_player.set_preview_active(True)

        self.window._shortcut_play_pause()

        self.assertEqual(engine_calls, ["play"])
        self.assertEqual(monitor_calls, ["pause_all"])

    def test_space_pauses_engine_when_engine_playing(self):
        engine_calls = self._stub_engine()
        monitor_calls = self._stub_monitor(playing=False)
        self.window._preview_engine._playing = True
        self.window._video_player.set_preview_active(True)

        self.window._shortcut_play_pause()

        self.assertEqual(engine_calls, ["pause"])
        self.assertEqual(monitor_calls, [])

    def test_space_pauses_source_when_source_playing(self):
        engine_calls = self._stub_engine()
        monitor_calls = self._stub_monitor(playing=True)
        self.window._video_player.set_preview_active(True)

        self.window._shortcut_play_pause()

        self.assertEqual(engine_calls, [])
        self.assertEqual(monitor_calls, ["play_pause"])

    def test_space_falls_back_to_source_without_preview(self):
        engine_calls = self._stub_engine()
        monitor_calls = self._stub_monitor(playing=False)
        self.window._video_player.set_preview_active(False)

        self.window._shortcut_play_pause()

        self.assertEqual(engine_calls, [])
        self.assertEqual(monitor_calls, ["play_pause"])

    def test_toggle_play_delegates_to_engine_when_preview_active(self):
        engine_calls = self._stub_engine()
        self.window._video_player.set_preview_active(True)

        self.window._video_player.toggle_play()

        self.assertEqual(engine_calls, ["play"])


if __name__ == "__main__":
    unittest.main()
