"""Premiere Pro UI Phase 2: dock layout, workspace switcher, tool
palette, master audio meter (PREMIERE_PRO_UI_PLAN Steps 2.1-2.4, D1/D2/D6).

Every control exercised here is genuinely wired: presets change dock
visibility/raise/splitter/meter, palette buttons drive ``set_tool``,
and the meter reads real timeline waveform peaks (paused) or decoded
preview PCM peaks (live, unit-tested at the tap helper).
"""

import math
import os
import struct
import unittest
from pathlib import Path

from src.core.audio_meter import compute_meter_level, linear_to_dbfs
from src.core.workspace_state import normalize_workspace
from src.ui.colors import PALETTE, expand

ROOT = Path(__file__).resolve().parents[2]


def _expanded_sheet() -> str:
    text = (ROOT / "src" / "ui" / "theme.qss").read_text(encoding="utf-8")
    for placeholder, name in (
        ("__SPIN_UP__", "spin_up.png"),
        ("__SPIN_DOWN__", "spin_down.png"),
    ):
        asset = (ROOT / "src" / "ui" / "assets" / name).as_posix()
        text = text.replace(placeholder, asset)
    return expand(text)


def _clip(track=2, start=0, duration=12000, waveform=(0.5,), **extra):
    data = {
        "track_index": track,
        "start": start,
        "duration": duration,
        "waveform": list(waveform),
    }
    data.update(extra)
    return data


class TestAudioMeterCore(unittest.TestCase):
    def test_silence_without_clips_or_overlap(self):
        self.assertEqual(compute_meter_level([]).peak_linear, 0.0)
        self.assertIsNone(compute_meter_level([]).peak_db)
        level = compute_meter_level([_clip()], position_ms=99999)
        self.assertEqual(level.peak_linear, 0.0)
        self.assertEqual(level.audible_clips, 0)

    def test_peak_at_playhead_with_gain(self):
        level = compute_meter_level(
            [_clip(waveform=(0.1, 0.5, 0.25))], position_ms=6000
        )
        self.assertEqual(level.audible_clips, 1)
        self.assertAlmostEqual(level.peak_linear, 0.5)
        self.assertAlmostEqual(level.peak_db, 20 * math.log10(0.5), places=6)
        boosted = compute_meter_level(
            [_clip(waveform=(0.5,), gain_db=6.0)], position_ms=0
        )
        self.assertAlmostEqual(boosted.peak_linear, 1.0, places=2)

    def test_muted_and_solo_rules(self):
        clips = [
            _clip(track=2, waveform=(0.8,)),
            _clip(track=3, start=0, waveform=(0.2,)),
        ]
        muted = compute_meter_level(clips, muted_tracks={2}, position_ms=10)
        self.assertAlmostEqual(muted.peak_linear, 0.2)
        soloed = compute_meter_level(clips, solo_tracks={3}, position_ms=10)
        self.assertAlmostEqual(soloed.peak_linear, 0.2)
        self.assertEqual(soloed.audible_clips, 1)

    def test_video_track_embedded_audio_counts(self):
        level = compute_meter_level(
            [_clip(track=1, waveform=(0.4,))], position_ms=10
        )
        self.assertAlmostEqual(level.peak_linear, 0.4)

    def test_dbfs_conversion(self):
        self.assertIsNone(linear_to_dbfs(0.0))
        self.assertAlmostEqual(linear_to_dbfs(1.0), 0.0)
        self.assertAlmostEqual(linear_to_dbfs(0.5), -6.0206, places=3)

    def test_workspace_key_tolerant_read(self):
        self.assertEqual(
            normalize_workspace({"workspace": "color"})["workspace"], "color"
        )
        self.assertNotIn("workspace", normalize_workspace({"workspace": "bogus"}))
        self.assertNotIn("workspace", normalize_workspace({"workspace": 3}))
        self.assertNotIn("workspace", normalize_workspace({}))

    def test_meter_tokens_present(self):
        self.assertEqual(PALETTE["meter-green"], "#2ecc71")
        self.assertEqual(PALETTE["meter-yellow"], "#f0c674")
        self.assertEqual(PALETTE["meter-red"], "#e05a4e")


try:
    from PySide6.QtWidgets import QApplication, QDockWidget, QPushButton

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestPhase2Widgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    # -- panel-level: palette + meter -------------------------------------

    def _panel(self):
        from src.ui.panels.timeline import TimelinePanel

        panel = TimelinePanel()
        panel.resize(1400, 500)
        panel.show()
        self.app.processEvents()
        return panel

    def _add_audio_clip(self, panel, track=2, duration=12000):
        clip = {
            "id": f"meter_clip_{track}",
            "name": "a.mp4",
            "path": "",
            "duration": duration,
            "in_point_ms": 0,
            "out_point_ms": duration,
            "speed": 1.0,
        }
        item = panel.add_clip_to_timeline(clip, track, 0)
        self.assertIsNotNone(item)
        return item

    def test_tool_palette_wired_and_not_duplicated(self):
        panel = self._panel()
        try:
            parent = panel._select_tool_btn.parent()
            self.assertEqual(parent.objectName(), "tool-palette")
            self.assertEqual(panel._razor_tool_btn.parent(), parent)
            razor_buttons = [
                b for b in panel.findChildren(QPushButton) if b.text() == "C"
            ]
            select_buttons = [
                b for b in panel.findChildren(QPushButton) if b.text() == "V"
            ]
            self.assertEqual(len(razor_buttons), 1)
            self.assertEqual(len(select_buttons), 1)

            panel._razor_tool_btn.click()
            self.app.processEvents()
            self.assertEqual(panel.current_tool, "razor")
            self.assertTrue(panel._razor_tool_btn.isChecked())
            self.assertFalse(panel._select_tool_btn.isChecked())

            panel._select_tool_btn.click()
            self.app.processEvents()
            self.assertEqual(panel.current_tool, "select")
            self.assertTrue(panel._select_tool_btn.isChecked())
        finally:
            panel.close()
            panel.deleteLater()
            self.app.processEvents()

    def test_meter_static_peak_and_mute(self):
        panel = self._panel()
        try:
            item = self._add_audio_clip(panel)
            panel.set_clip_waveform(item.clip_data["id"], [0.0, 0.5, 0.25])
            panel.set_playhead(6000)  # middle bucket of the clip
            self.app.processEvents()
            self.assertEqual(panel.audio_meter.levels(), (0.5, 0.5))
            self.assertIn("-6.0 dB", panel.audio_meter.toolTip())

            panel.set_track_mute(2, True)
            self.assertEqual(panel.audio_meter.levels(), (0.0, 0.0))
            self.assertIn("Silent", panel.audio_meter.toolTip())

            panel.set_track_mute(2, False)
            self.assertEqual(panel.audio_meter.levels(), (0.5, 0.5))

            panel.set_playhead(99999)  # clamps to end -> no audible clip
            self.assertEqual(panel.audio_meter.levels(), (0.0, 0.0))
        finally:
            panel.close()
            panel.deleteLater()
            self.app.processEvents()

    def test_meter_live_levels_win_over_static(self):
        panel = self._panel()
        try:
            item = self._add_audio_clip(panel)
            panel.set_clip_waveform(item.clip_data["id"], [0.9])
            panel.set_playhead(100)
            panel.set_audio_meter_live(True)
            panel.audio_meter.set_live_levels(0.25, 0.5)
            panel.refresh_audio_meter()  # must not overwrite live data
            self.assertEqual(panel.audio_meter.levels(), (0.25, 0.5))
            self.assertIn("live preview mix", panel.audio_meter.toolTip())
            panel.set_audio_meter_live(False)  # static reading resumes
            self.assertEqual(panel.audio_meter.levels(), (0.9, 0.9))
        finally:
            panel.close()
            panel.deleteLater()
            self.app.processEvents()

    def test_engine_channel_peaks_tap(self):
        from src.ui.preview_engine import PreviewEngine

        # Interleaved stereo Int16: L peak 16384 (0.5), R peak -32767 (~1.0).
        data = struct.pack("<6h", 16384, -32767, 100, -100, 0, 0)
        left, right = PreviewEngine._channel_peaks(data, 2)
        self.assertAlmostEqual(left, 0.5)
        self.assertAlmostEqual(right, 32767 / 32768.0)
        mono_left, mono_right = PreviewEngine._channel_peaks(data, 1)
        self.assertEqual(mono_left, mono_right)
        self.assertEqual(PreviewEngine._channel_peaks(b"", 2), (0.0, 0.0))

    def test_phase2_qss_no_parse_warnings(self):
        from PySide6.QtCore import qInstallMessageHandler

        messages = []
        panel = None
        previous = qInstallMessageHandler(lambda m, c, msg: messages.append(msg))
        try:
            self.app.setStyleSheet(_expanded_sheet())
            panel = self._panel()
            self.assertEqual(panel._tool_palette.objectName(), "tool-palette")
            self.assertEqual(panel.audio_meter.objectName(), "master-audio-meter")
            self.app.processEvents()
        finally:
            qInstallMessageHandler(previous)
            self.app.setStyleSheet("")
            if panel is not None:
                panel.close()
                panel.deleteLater()
            self.app.processEvents()
        warnings = [m for m in messages if "Could not parse stylesheet" in m]
        self.assertEqual(warnings, [])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestPhase2MainWindow(unittest.TestCase):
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
        self.app.processEvents()

    def _dock(self, name):
        return self.window.findChild(QDockWidget, name)

    def test_default_four_quadrant_arrangement(self):
        from PySide6.QtCore import Qt

        source = self._dock("source_monitor_dock")
        media = self._dock("media_bin_dock")
        properties = self._dock("properties_dock")
        effects = self._dock("effects_dock")
        color = self._dock("color_dock")
        export = self._dock("export_dock")
        self.assertEqual(self.window.dockWidgetArea(source), Qt.LeftDockWidgetArea)
        self.assertEqual(self.window.dockWidgetArea(media), Qt.LeftDockWidgetArea)
        self.assertEqual(self.window.dockWidgetArea(color), Qt.RightDockWidgetArea)
        # Premiere 3-top layout: Effect Controls has its OWN right dock
        # (tabified with Color), NOT tabified with the Source Monitor,
        # so Source | Program | Effect Controls sit side-by-side.
        self.assertEqual(
            self.window.dockWidgetArea(properties), Qt.RightDockWidgetArea
        )
        self.assertNotIn(properties, self.window.tabifiedDockWidgets(source))
        self.assertIn(effects, self.window.tabifiedDockWidgets(media))
        # Source and Effect Controls are visible simultaneously.
        self.assertFalse(source.isHidden())
        self.assertFalse(properties.isHidden())
        # Top-left quadrant sits above bottom-left quadrant.
        self.assertLess(source.geometry().top(), media.geometry().top())
        self.assertEqual(self.window._active_workspace, "editing")
        self.assertTrue(self.window._workspace_actions["editing"].isChecked())
        # Right column starts hidden in Editing (polish: single Color
        # panel only in Color workspace); show it to query the tab group
        # (last, since showing it diverges from the Editing preset).
        color.setVisible(True)
        export.setVisible(True)
        self.app.processEvents()
        self.assertIn(export, self.window.tabifiedDockWidgets(color))
        self.assertIn(color, self.window.tabifiedDockWidgets(properties))

    def test_switcher_presets_and_exclusive_checks(self):
        color_action = self.window._workspace_actions["color"]
        color_action.trigger()
        self.app.processEvents()
        self.assertTrue(self._dock("source_monitor_dock").isHidden())
        self.assertFalse(self._dock("color_dock").isHidden())
        self.assertTrue(color_action.isChecked())
        self.assertFalse(self.window._workspace_actions["editing"].isChecked())
        self.assertEqual(self.window._active_workspace, "color")

        self.window._workspace_actions["audio"].trigger()
        self.app.processEvents()
        self.assertEqual(self.window._active_workspace, "audio")
        self.assertTrue(self.window._timeline_panel.audio_meter.is_expanded())
        self.assertFalse(self._dock("source_monitor_dock").isHidden())

        self.window._workspace_actions["editing"].trigger()
        self.app.processEvents()
        self.assertFalse(self.window._timeline_panel.audio_meter.is_expanded())

        self.assertFalse(self.window.apply_workspace_preset("bogus"))

    def test_manual_dock_change_clears_active_workspace(self):
        self.window.apply_workspace_preset("editing")
        self.assertEqual(self.window._active_workspace, "editing")
        # Editing preset: color/export docks start hidden (single right
        # column only in Color workspace), so diverge on a visible dock.
        self._dock("source_monitor_dock").setVisible(False)
        self.app.processEvents()
        self.assertIsNone(self.window._active_workspace)
        for action in self.window._workspace_actions.values():
            self.assertFalse(action.isChecked())

    def test_workspace_name_persists_in_state_round_trip(self):
        self.window.apply_workspace_preset("effects")
        state = self.window.workspace_state()
        self.assertEqual(state["workspace"], "effects")
        self.window.apply_workspace_preset("editing")
        self.assertTrue(self.window.apply_workspace_state(state))
        self.assertEqual(self.window._active_workspace, "effects")
        self.assertTrue(self.window._workspace_actions["effects"].isChecked())


if __name__ == "__main__":
    unittest.main()
