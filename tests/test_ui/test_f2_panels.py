"""Phase F2 UI tests: Captions panel, timeline subtitles undo, EC stopwatches."""

import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QToolButton

from src.ui.panels.subtitles import CaptionsPanel
from src.ui.panels.timeline import TimelinePanel
from src.ui.panels.workspace import EffectControlsPanel


def _app():
    return QApplication.instance() or QApplication([])


class TestCaptionsPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = _app()

    def setUp(self):
        self.panel = CaptionsPanel()
        self.panel.show()
        self.emitted = []
        self.panel.cues_changed.connect(lambda cues: self.emitted.append(cues))

    def tearDown(self):
        self.panel.hide()

    def test_import_srt_file(self):
        with tempfile.NamedTemporaryFile(
            "w", suffix=".srt", delete=False, encoding="utf-8"
        ) as fh:
            fh.write(
                "1\n00:00:01,000 --> 00:00:02,000\nFirst\n\n"
                "2\n00:00:03,000 --> 00:00:04,000\nSecond\n"
            )
            path = fh.name
        try:
            count = self.panel.import_srt_file(path)
        finally:
            os.unlink(path)
        self.assertEqual(count, 2)
        cues = self.panel.get_cues()
        self.assertEqual(len(cues), 2)
        self.assertEqual(cues[0]["text"], "First")
        self.assertTrue(self.emitted)

    def test_add_at_playhead_update_delete(self):
        self.panel.set_playhead_ms(1500)
        self.panel.add_cue_at_playhead()
        cues = self.panel.get_cues()
        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0]["start_ms"], 1500)
        self.assertEqual(cues[0]["end_ms"], 3500)

        self.panel._list.setCurrentRow(0)
        self.panel._text_edit.setText("Edited text")
        self.panel._start_spin.setValue(1000)
        self.panel._end_spin.setValue(2000)
        self.panel.update_selected_cue()
        cues = self.panel.get_cues()
        self.assertEqual(cues[0]["text"], "Edited text")
        self.assertEqual(cues[0]["start_ms"], 1000)

        self.panel.delete_selected_cue()
        self.assertEqual(self.panel.get_cues(), [])


class TestTimelineSubtitlesUndo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = _app()

    def setUp(self):
        self.panel = TimelinePanel()
        self.panel.show()

    def tearDown(self):
        self.panel.hide()

    def test_set_subtitles_undo_redo(self):
        cue = {
            "start_ms": 500,
            "end_ms": 2500,
            "text": "Undo me",
            "style": {"font_size": 40, "color": "cyan", "position": "top"},
        }
        self.assertTrue(self.panel.add_subtitle_cue(cue))
        self.assertEqual(len(self.panel.get_subtitles()), 1)
        self.assertEqual(self.panel.subtitle_at(1000)["text"], "Undo me")
        self.assertTrue(self.panel.undo())
        self.assertEqual(self.panel.get_subtitles(), [])
        self.assertTrue(self.panel.redo())
        self.assertEqual(len(self.panel.get_subtitles()), 1)

    def test_update_and_delete_cue(self):
        self.panel.set_subtitles(
            [{"start_ms": 0, "end_ms": 1000, "text": "a"}], commit=False
        )
        self.assertTrue(self.panel.update_subtitle_cue(0, {"text": "b"}))
        self.assertEqual(self.panel.get_subtitles()[0]["text"], "b")
        self.assertTrue(self.panel.delete_subtitle_cue(0))
        self.assertEqual(self.panel.get_subtitles(), [])
        self.assertFalse(self.panel.delete_subtitle_cue(0))


def _clip_with_scale_kf():
    return {
        "id": "v1",
        "name": "clip.mp4",
        "path": "C:/media/clip.mp4",
        "start_ms": 1000,
        "duration": 3000,
        "in_point_ms": 0,
        "out_point_ms": 3000,
        "speed": 1.0,
        "keyframes": {
            "scale": [
                {"time_ms": 0, "value": 1.0, "interpolation": "linear"},
                {"time_ms": 2000, "value": 2.0, "interpolation": "linear"},
            ]
        },
    }


class TestEffectControlsStopwatches(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = _app()

    def setUp(self):
        self.panel = EffectControlsPanel()
        self.panel.show()
        self.emitted = []
        self.panel.properties_changed.connect(lambda data: self.emitted.append(data))

    def tearDown(self):
        self.panel.hide()

    def _btn(self, name):
        return self.panel.findChild(QToolButton, name)

    def test_set_clip_checks_stopwatch_and_evaluates(self):
        self.panel.set_clip(_clip_with_scale_kf())
        btn = self._btn("kf-scale-btn")
        self.assertIsNotNone(btn)
        self.assertTrue(btn.isChecked())
        self.assertTrue(self.panel._motion_toggle.isChecked())
        # Playhead 2500 with clip start 1000 -> local 1500 of 0..2000
        # scale ramp 1.0 -> 2.0 evaluates to 1.75.
        self.panel.set_playhead_ms(2500)
        self.assertEqual(self.panel._motion_scale.value(), 175)

    def test_stopwatch_adds_and_removes_keyframe(self):
        self.panel.set_clip(_clip_with_scale_kf())
        self.panel.set_playhead_ms(2500)  # local 1500
        btn = self._btn("kf-pos-x-btn")
        self.assertIsNotNone(btn)
        self.panel._pos_x.setValue(42)
        btn.click()
        self.assertTrue(btn.isChecked())
        self.panel._apply()
        self.assertTrue(self.emitted)
        kf = self.emitted[-1].get("keyframes") or {}
        self.assertIn("pos_x", kf)
        times = [entry["time_ms"] for entry in kf["pos_x"]]
        self.assertIn(1500, times)
        # Click again at same local time removes the keyframe.
        btn.click()
        self.assertFalse(btn.isChecked())
        self.panel._apply()
        kf = self.emitted[-1].get("keyframes") or {}
        self.assertNotIn("pos_x", kf)

    def test_apply_motion_toggle_off_drops_motion_keyframes(self):
        self.panel.set_clip(_clip_with_scale_kf())
        self.panel._motion_toggle.setChecked(False)
        self.panel._apply()
        kf = self.emitted[-1].get("keyframes") or {}
        self.assertNotIn("scale", kf)
        self.assertNotIn("pos_x", kf)


class TestMainWindowCaptionsSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = _app()

    def test_captions_dock_registered(self):
        from src.ui.main_window import MainWindow

        window = MainWindow(config={})
        try:
            window.show()
            self._app.processEvents()
            self.assertIsNotNone(window._captions_panel)
            self.assertEqual(window._captions_dock.objectName(), "captions_dock")
            self.assertIn(window._captions_dock, window._all_docks())
            self.assertIn(
                "captions_dock",
                MainWindow.WORKSPACE_PRESETS["editing"]["visible"],
            )
            self.assertIn(
                "captions_dock",
                MainWindow.WORKSPACE_PRESETS["effects"]["visible"],
            )
            self.assertIn("captions_dock", window._panel_actions)
            # Panel edit flows into the timeline (undoable) store.
            window._captions_panel.set_playhead_ms(1500)
            window._captions_panel.add_cue_at_playhead()
            self._app.processEvents()
            cues = window._timeline_panel.get_subtitles()
            self.assertEqual(len(cues), 1)
            self.assertEqual(cues[0]["start_ms"], 1500)
            data = window._sequence_export_data()
            self.assertIsNone(data)  # no clips yet: provider returns None
        finally:
            window._dirty = False
            window.hide()
            window.close()
            self._app.processEvents()


if __name__ == "__main__":
    unittest.main()
