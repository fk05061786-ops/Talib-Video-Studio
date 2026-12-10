"""UI polish pass (post-Phase-4 gaps): Editing workspace centering,
Program Monitor layout, Effect Controls title/padding, async import,
timeline waveform gating, clean top toolbar, relocated preview-mode
combo, and zero QSS parse warnings.

Every control exercised here is genuinely wired: presets toggle real
dock visibility, the player combo drives ``PreviewEngine.set_mode``
through ``MainWindow._set_preview_mode``, import probes run on pool
workers and finish on the GUI thread, and waveform attachment is
gated on the clip's live track kind.
"""

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def _expanded_sheet() -> str:
    from src.ui.colors import expand

    text = (ROOT / "src" / "ui" / "theme.qss").read_text(encoding="utf-8")
    for placeholder, name in (
        ("__SPIN_UP__", "spin_up.png"),
        ("__SPIN_DOWN__", "spin_down.png"),
    ):
        asset = (ROOT / "src" / "ui" / "assets" / name).as_posix()
        text = text.replace(placeholder, asset)
    return expand(text)


_FAKE_INFO = {
    "duration": 2.0,
    "resolution": "1280x720",
    "fps": 25.0,
    "format": "mp4",
    "size": 5,
}


try:
    from PySide6.QtWidgets import QApplication, QComboBox, QDockWidget, QLabel

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestUIPolishGaps2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ui_polish_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _window(self):
        from src.ui.main_window import MainWindow

        window = MainWindow(config={})
        window.show()
        self.app.processEvents()
        return window

    def _close(self, window):
        window._dirty = False
        window.close()
        self.app.processEvents()

    def _dock(self, window, name):
        return window.findChild(QDockWidget, name)

    def _pump_import(self, window, timeout=10.0):
        deadline = time.monotonic() + timeout
        while window._import_pending and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.02)
        self.app.processEvents()

    # -- 1. Editing workspace: no right Color dock -------------------------

    def test_editing_workspace_hides_color_and_export_docks(self):
        window = self._window()
        try:
            self.assertEqual(window._active_workspace, "editing")
            self.assertTrue(self._dock(window, "color_dock").isHidden())
            self.assertTrue(self._dock(window, "export_dock").isHidden())
            self.assertFalse(self._dock(window, "source_monitor_dock").isHidden())

            window.apply_workspace_preset("color")
            self.app.processEvents()
            self.assertFalse(self._dock(window, "color_dock").isHidden())

            window.apply_workspace_preset("editing")
            self.app.processEvents()
            self.assertTrue(self._dock(window, "color_dock").isHidden())
            self.assertTrue(self._dock(window, "export_dock").isHidden())
        finally:
            self._close(window)

    # -- 6. Top toolbar clean; combo lives in the Program Monitor ---------

    def test_toolbar_has_no_file_timecode_or_quality_widgets(self):
        from PySide6.QtWidgets import QToolBar

        window = self._window()
        try:
            toolbar = window.findChild(QToolBar, "main_toolbar")
            self.assertIsNotNone(toolbar)
            self.assertIs(toolbar, window._main_toolbar)
            label_names = {
                w.objectName() for w in toolbar.findChildren(QLabel)
            }
            self.assertNotIn("file-status", label_names)
            self.assertNotIn("timecode-display", label_names)
            combo_names = {
                w.objectName() for w in toolbar.findChildren(QComboBox)
            }
            self.assertNotIn("preview_mode", combo_names)
            # The combo is relocated into the Program Monitor (player) and
            # MainWindow keeps an alias to it.
            player = window._video_player
            self.assertEqual(player.preview_mode_combo.objectName(), "preview_mode")
            self.assertIs(window._preview_mode_combo, player.preview_mode_combo)
            self.assertIn(
                player.preview_mode_combo, player.findChildren(QComboBox)
            )
        finally:
            self._close(window)

    def test_player_preview_combo_drives_engine_mode(self):
        window = self._window()
        try:
            calls = []

            class _FakeEngine:
                def set_mode(self, mode):
                    calls.append(mode)

            real_engine = window._preview_engine
            window._preview_engine = _FakeEngine()
            try:
                # Combo starts at Half (auto mode for the default
                # 1920x1080 project), so move away first.
                window._video_player.preview_mode_combo.setCurrentText("Quarter")
                self.app.processEvents()
                self.assertEqual(calls, ["quarter"])
                window._video_player.preview_mode_combo.setCurrentText("Half")
                self.app.processEvents()
                self.assertEqual(calls, ["quarter", "half"])
            finally:
                window._preview_engine = real_engine
        finally:
            self._close(window)

    # -- 2. Program Monitor: slider full-width below the video -----------

    def test_program_monitor_slider_below_video_in_vbox(self):
        from PySide6.QtWidgets import QVBoxLayout

        window = self._window()
        try:
            player = window._video_player
            slider = player._timeline_slider
            middle = None
            stack = [player.layout()]
            while stack:
                lay = stack.pop()
                if lay is None:
                    continue
                if lay.indexOf(slider) >= 0:
                    middle = lay
                    break
                for i in range(lay.count()):
                    sub = lay.itemAt(i).layout()
                    if sub is not None:
                        stack.append(sub)
            self.assertIsInstance(middle, QVBoxLayout)
            video_index = middle.indexOf(player._video_widget)
            preview_index = middle.indexOf(player._preview_widget)
            slider_index = middle.indexOf(slider)
            self.assertGreaterEqual(video_index, 0)
            self.assertGreater(slider_index, video_index)
            self.assertGreater(slider_index, preview_index)
            # Slider is last: directly underneath the video canvas, full width.
            self.assertEqual(slider_index, middle.count() - 1)
        finally:
            self._close(window)

    # -- 3. Effect Controls: amp escaping + top padding -------------------

    def test_effect_controls_fades_label_and_scroll_padding(self):
        from PySide6.QtWidgets import QScrollArea

        from src.ui.panels.workspace import EffectControlsPanel

        panel = EffectControlsPanel()
        panel.show()
        self.app.processEvents()
        try:
            self.assertEqual(panel._fade_toggle.text(), "Fades && Opacity")
            scroll = panel.findChild(QScrollArea)
            self.assertIsNotNone(scroll)
            body = scroll.widget()
            self.assertIsNotNone(body)
            layout = body.layout()
            self.assertIsNotNone(layout)
            self.assertGreaterEqual(layout.contentsMargins().top(), 8)
        finally:
            panel.close()
            panel.deleteLater()
            self.app.processEvents()

    # -- 5. Timeline: waveforms belong on audio tracks only ---------------

    def _timeline_panel(self):
        from src.ui.panels.timeline import TimelinePanel

        panel = TimelinePanel()
        panel.resize(1400, 500)
        panel.show()
        self.app.processEvents()
        return panel

    def _add_clip(self, panel, clip_id, track, duration=12000, start=0):
        clip = {
            "id": clip_id,
            "name": f"{clip_id}.mp4",
            "path": "",
            "duration": duration,
            "in_point_ms": 0,
            "out_point_ms": duration,
            "speed": 1.0,
        }
        item = panel.add_clip_to_timeline(clip, track, start)
        self.assertIsNotNone(item)
        return item

    def test_waveform_gated_and_cleared_when_moving_to_video_track(self):
        panel = self._timeline_panel()
        try:
            audio_item = self._add_clip(panel, "kind_audio", 2)
            panel.set_clip_waveform(audio_item.clip_data["id"], [0.5, 0.9])
            self.assertTrue(audio_item.waveform)

            panel.move_clip(audio_item.clip_data["id"], 1, 0)
            self.app.processEvents()
            self.assertFalse(audio_item.is_audio)
            self.assertFalse(audio_item.waveform)

            video_item = self._add_clip(
                panel, "kind_video", 1, duration=6000, start=12000
            )
            panel.set_clip_waveform(video_item.clip_data["id"], [0.9])
            self.assertFalse(video_item.waveform)
        finally:
            panel.close()
            panel.deleteLater()
            self.app.processEvents()

    # -- 4. Async import ----------------------------------------------------

    def test_import_single_with_info_skips_probe(self):
        import src.ui.main_window as mw_module

        window = self._window()
        try:
            path = self.tmp / "direct.mp4"
            path.write_bytes(b"x")
            before = window._timeline_panel.snapshot().clips
            with patch.object(
                mw_module,
                "get_media_info",
                side_effect=AssertionError("probe must be skipped when info given"),
            ), patch.object(window._video_player, "load_media", return_value=None):
                window._import_single_file(path, info=dict(_FAKE_INFO))
            self.app.processEvents()
            after = window._timeline_panel.snapshot().clips
            self.assertEqual(len(after), len(before) + 2)
        finally:
            self._close(window)

    def test_async_single_import_completes_on_gui_thread(self):
        import src.ui.main_window as mw_module

        window = self._window()
        try:
            path = self.tmp / "async_single.mp4"
            path.write_bytes(b"x")
            before = window._timeline_panel.snapshot().clips
            with patch.object(
                mw_module, "get_media_info", return_value=dict(_FAKE_INFO)
            ), patch.object(window._video_player, "load_media", return_value=None):
                window._start_import_single(str(path))
                self._pump_import(window)
            self.assertFalse(window._import_pending)
            self.assertTrue(window.import_btn.isEnabled())
            after = window._timeline_panel.snapshot().clips
            self.assertEqual(len(after), len(before) + 2)
            self.assertIn(
                "async_single.mp4",
                [c.name for c in window._project.media_clips],
            )
        finally:
            self._close(window)

    def test_async_bulk_import_adds_records_and_reports(self):
        import src.ui.main_window as mw_module

        window = self._window()
        try:
            paths = []
            for name in ("bulk_a.mp4", "bulk_b.mp4"):
                p = self.tmp / name
                p.write_bytes(b"x")
                paths.append(str(p))
            with patch.object(
                mw_module, "get_media_info", return_value=dict(_FAKE_INFO)
            ):
                window._start_bulk_import(paths)
                self._pump_import(window)
            self.assertFalse(window._import_pending)
            names = [c.name for c in window._project.media_clips]
            self.assertIn("bulk_a.mp4", names)
            self.assertIn("bulk_b.mp4", names)
            self.assertIn(
                "Imported 2, skipped 0 (already in project), failed 0",
                window.status_bar.currentMessage(),
            )
        finally:
            self._close(window)

    # -- QSS zero parse warnings -------------------------------------------

    def test_qss_zero_parse_warnings_polish(self):
        from PySide6.QtCore import qInstallMessageHandler

        messages = []
        window = None
        previous = qInstallMessageHandler(lambda m, c, msg: messages.append(msg))
        try:
            self.app.setStyleSheet(_expanded_sheet())
            window = self._window()
            self.app.processEvents()
        finally:
            qInstallMessageHandler(previous)
            self.app.setStyleSheet("")
            if window is not None:
                self._close(window)
        warnings = [m for m in messages if "Could not parse stylesheet" in m]
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
