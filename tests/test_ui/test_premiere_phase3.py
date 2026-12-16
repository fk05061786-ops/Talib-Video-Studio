"""Premiere Pro UI Phase 3: track targets, J/K/L shuttle, timecode entry,
registry-driven shortcuts dialog, hidden-track fixes (PLAN Steps 3.1-3.4).

Core logic (timecode parsing, shuttle acceleration, hidden-track undo
round-trip, project targets) is unit-tested Qt-free; widgets are exercised
offscreen with stub media players so shuttle rates and entry seeks are
asserted on real calls, not just widget state.
"""

import os
import unittest
from pathlib import Path
from unittest import mock

from src.core.project_file import ProjectDocument, deserialize_project
from src.core.shortcuts import SHORTCUTS, resolve_shortcut
from src.core.timecode import parse_timecode, shuttle_rate_after
from src.core.timeline import TimelineManager
from src.core.undo import TimelineState, apply_state_to_manager, state_from_manager
from src.ui.colors import expand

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


class _StubPlayer:
    """Minimal QMediaPlayer stand-in recording shuttle-relevant calls."""

    def __init__(self, position=10000, duration=20000):
        self.pos = position
        self.dur = duration
        self.rate = 1.0
        self.plays = 0
        self.pauses = 0
        self.positions = []

    def setPlaybackRate(self, rate):
        self.rate = float(rate)

    def play(self):
        self.plays += 1

    def pause(self):
        self.pauses += 1

    def position(self):
        return self.pos

    def duration(self):
        return self.dur

    def setPosition(self, ms):
        self.pos = int(ms)
        self.positions.append(int(ms))


class TestPhase3Core(unittest.TestCase):
    def test_parse_timecode_valid_forms(self):
        cases = [
            ("00:00:02:00", 30, 2000),
            ("00:01:00:00", 30, 60000),
            ("01:02:03:04", 30, 3600000 + 120000 + 3000 + 133),
            ("02:03", 30, 2100),  # SS:FF
            ("01:02:03", 30, 62100),  # MM:SS:FF
            ("00:00:01:15", 30, 1500),
            ("00:00:01:12", 24, 1500),
            ("2.5", 30, 2500),  # plain seconds
            ("2", 30, 2000),
            ("90", 30, 90000),
            (" 00:00:02:00 ", 30, 2000),
        ]
        for text, fps, expected in cases:
            self.assertEqual(parse_timecode(text, fps), expected, (text, fps))

    def test_parse_timecode_invalid_forms(self):
        for text in (
            "",
            "xx",
            "-1",
            "01:02:03:04:05",
            "00:00:61:00",  # seconds >= 60 with higher parts present
            "00:60:00:00",  # minutes >= 60 with hours present
            "00:00:01:30",  # frames >= fps (30)
            "1:2:3:4:5",
            "ab:00",
            "00:00:02:00x",
        ):
            self.assertIsNone(parse_timecode(text, 30), text)

    def test_shuttle_rate_after_accelerates_and_clamps(self):
        rate = 0.0
        for expected in (1.0, 2.0, 4.0, 4.0):
            rate = shuttle_rate_after(rate, 1)
            self.assertEqual(rate, expected)
        rate = 0.0
        for expected in (-1.0, -2.0, -4.0, -4.0):
            rate = shuttle_rate_after(rate, -1)
            self.assertEqual(rate, expected)
        # Opposite direction restarts at +/-1 (Premiere behaviour).
        self.assertEqual(shuttle_rate_after(4.0, -1), -1.0)
        self.assertEqual(shuttle_rate_after(-2.0, 1), 1.0)
        # K / stop.
        self.assertEqual(shuttle_rate_after(4.0, 0), 0.0)
        self.assertEqual(shuttle_rate_after(0.0, 0), 0.0)

    def test_undo_hidden_tracks_round_trip(self):
        manager = TimelineManager()
        manager.tracks[0].is_hidden = True
        manager.tracks[1].is_muted = True
        state = state_from_manager(manager)
        self.assertEqual(state.hidden_tracks, [0])

        fresh = TimelineManager()
        apply_state_to_manager(state, fresh)
        self.assertTrue(fresh.tracks[0].is_hidden)
        self.assertFalse(fresh.tracks[1].is_hidden)
        self.assertTrue(fresh.tracks[1].is_muted)

        # Clearing must reset hidden too (historical hardcoded-[] bug).
        apply_state_to_manager(TimelineState(), fresh)
        self.assertFalse(fresh.tracks[0].is_hidden)
        self.assertFalse(fresh.tracks[1].is_muted)

    def test_timeline_state_copy_carries_targets(self):
        state = TimelineState(
            hidden_tracks=[1], video_target=-1, audio_target=2
        )
        copied = state.copy()
        self.assertEqual(copied.video_target, -1)
        self.assertEqual(copied.audio_target, 2)
        self.assertEqual(copied.hidden_tracks, [1])
        copied.hidden_tracks.append(3)
        self.assertEqual(state.hidden_tracks, [1])

    def test_project_file_target_round_trip(self):
        doc = ProjectDocument(
            name="Targets",
            timeline=TimelineState(
                hidden_tracks=[3], video_target=-1, audio_target=2
            ),
        )
        payload = doc.to_dict()
        self.assertEqual(payload["timeline"]["video_target"], -1)
        self.assertEqual(payload["timeline"]["audio_target"], 2)
        back = deserialize_project(payload)
        self.assertEqual(back.timeline.video_target, -1)
        self.assertEqual(back.timeline.audio_target, 2)
        self.assertEqual(back.timeline.hidden_tracks, [3])

        # Older files without the keys read as unspecified (None).
        legacy = doc.to_dict()
        del legacy["timeline"]["video_target"]
        del legacy["timeline"]["audio_target"]
        back_legacy = deserialize_project(legacy)
        self.assertIsNone(back_legacy.timeline.video_target)
        self.assertIsNone(back_legacy.timeline.audio_target)


try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestPhase3Widgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def _panel(self):
        from src.ui.panels.timeline import TimelinePanel

        panel = TimelinePanel()
        panel.resize(1400, 500)
        panel.show()
        self.app.processEvents()
        return panel

    def _close(self, widget):
        widget.close()
        widget.deleteLater()
        self.app.processEvents()

    def _add_clip(self, panel, track=0, clip_id="p3_clip", start=0, duration=6000):
        clip = {
            "id": clip_id,
            "name": "a.mp4",
            "path": "",
            "duration": duration,
            "in_point_ms": 0,
            "out_point_ms": duration,
            "speed": 1.0,
        }
        item = panel.add_clip_to_timeline(clip, track, start)
        self.assertIsNotNone(item)
        return item

    # -- Step 3.1 track targets -------------------------------------------

    def test_track_targets_defaults_radio_and_off(self):
        panel = self._panel()
        try:
            self.assertEqual(panel.video_target(), 1)
            self.assertEqual(panel.audio_target(), 2)
            headers = panel._track_headers
            self.assertEqual(len(headers), 4)
            self.assertTrue(headers[1].target_btn.isChecked())  # V1
            self.assertTrue(headers[2].target_btn.isChecked())  # A1
            self.assertFalse(headers[0].target_btn.isChecked())
            self.assertFalse(headers[3].target_btn.isChecked())

            # Radio: checking V2 (index 0) unchecks V1.
            headers[0].target_btn.click()
            self.app.processEvents()
            self.assertEqual(panel.video_target(), 0)
            self.assertTrue(headers[0].target_btn.isChecked())
            self.assertFalse(headers[1].target_btn.isChecked())
            self.assertEqual(panel.audio_target(), 2)

            # Unchecking the active target turns the output off.
            headers[0].target_btn.click()
            self.app.processEvents()
            self.assertIsNone(panel.video_target())
            self.assertFalse(headers[0].target_btn.isChecked())
            self.assertFalse(headers[1].target_btn.isChecked())

            snapshot = panel.snapshot()
            self.assertEqual(snapshot.video_target, -1)
            self.assertEqual(snapshot.audio_target, 2)

            # -1 (off) restores as off; None falls back to defaults.
            panel.apply_state(snapshot)
            self.assertIsNone(panel.video_target())
            panel.apply_state(
                TimelineState(video_target=None, audio_target=None)
            )
            self.assertEqual(panel.video_target(), 1)
            self.assertEqual(panel.audio_target(), 2)
        finally:
            self._close(panel)

    def test_paste_retargets_to_active_patch(self):
        panel = self._panel()
        try:
            item = self._add_clip(panel, track=0)
            panel._clipboard = [dict(item.clip_data)]
            panel.set_playhead(5000)
            self.assertTrue(panel.paste_clips())
            tracks = sorted(
                int(c.clip_data["track_index"]) for c in panel._clips
            )
            # Original on V2 (0); pasted copy retargeted to V1 (1).
            self.assertEqual(tracks, [0, 1])
        finally:
            self._close(panel)

    def test_monitor_shuttle_entry_and_goto(self):
        from src.ui.panels.monitor import MonitorPanel

        panel = MonitorPanel(mode="source")
        panel.show()
        self.app.processEvents()
        panel.connect_signals()
        stub = _StubPlayer()
        panel._source_player = stub
        try:
            self.assertEqual(panel._goto_start_btn.objectName(), "goto_start_btn")
            self.assertEqual(panel._goto_end_btn.objectName(), "goto_end_btn")
            self.assertEqual(panel._timecode_entry.objectName(), "timecode-entry")
            self.assertEqual(panel._timecode_entry.styleSheet(), "")

            # L accelerates 1x -> 2x -> 4x and clamps.
            self.assertEqual(panel.shuttle_step(1), 1.0)
            self.assertEqual(panel.shuttle_step(1), 2.0)
            self.assertEqual(stub.rate, 2.0)
            self.assertGreaterEqual(stub.plays, 1)
            self.assertEqual(panel.shuttle_step(1), 4.0)
            self.assertEqual(panel.shuttle_step(1), 4.0)

            # K pauses and resets the rate.
            self.assertEqual(panel.shuttle_pause(), 0.0)
            self.assertEqual(panel.get_shuttle_rate(), 0.0)
            self.assertEqual(stub.rate, 1.0)
            self.assertGreaterEqual(stub.pauses, 1)

            # J steps backwards on the timer (no native negative rate).
            self.assertEqual(panel.shuttle_step(-1), -1.0)
            self.assertTrue(panel._shuttle_timer.isActive())
            self.assertEqual(stub.rate, 1.0)
            panel._shuttle_tick()
            self.assertEqual(stub.pos, 10000 - 33)  # one frame @30fps
            panel.shuttle_pause()
            self.assertFalse(panel._shuttle_timer.isActive())

            panel.goto_start()
            self.assertEqual(stub.pos, 0)

            # Editable timecode entry seeks; invalid flashes + restores.
            seen = []
            panel.set_position = lambda ms: seen.append(ms)
            panel._timecode_entry.setText("00:00:01:15")
            panel._on_timecode_entry()
            self.assertEqual(seen, [1500])

            messages = []
            panel.message_requested.connect(messages.append)
            panel._timecode_label.setText("00:00:05:00")
            panel._timecode_entry.setText("xx")
            panel._on_timecode_entry()
            self.assertTrue(panel._timecode_entry.property("timecodeInvalid"))
            self.assertEqual(panel._timecode_entry.text(), "00:00:05:00")
            self.assertTrue(messages and "Invalid timecode" in messages[0])
        finally:
            panel.shuttle_pause()
            self._close(panel)

    def test_player_shuttle_entry_and_goto_buttons(self):
        from src.ui.player import VideoPlayerWidget

        widget = VideoPlayerWidget()
        widget.show()
        self.app.processEvents()
        stub = _StubPlayer()
        widget._media_player = stub
        try:
            self.assertEqual(widget._timecode_entry.objectName(), "timecode-entry")
            self.assertEqual(widget.goto_start_btn.objectName(), "goto_start_btn")
            self.assertEqual(widget.goto_end_btn.objectName(), "goto_end_btn")

            self.assertEqual(widget.shuttle_step(1), 1.0)
            self.assertEqual(widget.shuttle_step(1), 2.0)
            self.assertEqual(stub.rate, 2.0)
            self.assertEqual(widget.shuttle_pause(), 0.0)
            self.assertEqual(widget.get_shuttle_rate(), 0.0)
            self.assertEqual(stub.rate, 1.0)

            self.assertEqual(widget.shuttle_step(-1), -1.0)
            self.assertTrue(widget._shuttle_timer.isActive())
            widget._shuttle_tick()
            self.assertEqual(stub.pos, 10000 - 33)
            widget.shuttle_pause()

            seen = []
            widget.seek_to = lambda ms: seen.append(ms)
            widget._timecode_entry.setText("00:00:02:00")
            widget._on_timecode_entry()
            self.assertEqual(seen, [2000])

            messages = []
            widget.message_requested.connect(messages.append)
            widget.monitor_timecode.setText("00:00:07:00")
            widget._timecode_entry.setText("bogus")
            widget._on_timecode_entry()
            self.assertTrue(widget._timecode_entry.property("timecodeInvalid"))
            self.assertEqual(widget._timecode_entry.text(), "00:00:07:00")
            self.assertTrue(messages and "Invalid timecode" in messages[0])
        finally:
            widget.shuttle_pause()
            self._close(widget)

    def test_engine_hidden_tracks_and_shuttle_tick(self):
        from src.ui.preview_engine import PreviewEngine

        engine = PreviewEngine()
        try:
            engine.set_state_provider(
                lambda: {
                    "clips": [
                        {
                            "id": "c1",
                            "path": "x.mp4",
                            "start": 0,
                            "duration": 1000,
                            "track_index": 0,
                        }
                    ],
                    "hidden_tracks": [2],
                    "fps": 30,
                }
            )
            data = engine._timeline_data()
            self.assertIsNotNone(data)
            _raw, state, _fps, _res, _types, _defaults = data
            self.assertEqual(state.hidden_tracks, [2])

            engine._duration_frames = 1000
            engine._frame = 100
            self.assertEqual(engine.set_shuttle_rate(-2.0), -2.0)
            engine._shuttle_tick()
            self.assertEqual(engine._frame, 98)
            self.assertEqual(engine.set_shuttle_rate(0.0), 0.0)
            self.assertFalse(engine._shuttle_timer.isActive())
            self.assertEqual(engine.get_shuttle_rate(), 0.0)
        finally:
            engine.set_shuttle_rate(0.0)
            engine.deleteLater()
            self.app.processEvents()

    def test_phase3_qss_no_parse_warnings(self):
        from PySide6.QtCore import qInstallMessageHandler

        from src.ui.panels.monitor import MonitorPanel

        messages = []
        widgets = []
        previous = qInstallMessageHandler(lambda m, c, msg: messages.append(msg))
        try:
            self.app.setStyleSheet(_expanded_sheet())
            panel = self._panel()
            widgets.append(panel)
            monitor = MonitorPanel(mode="source")
            monitor.show()
            widgets.append(monitor)
            self.app.processEvents()
            self.assertEqual(
                panel._track_headers[1].target_btn.objectName(),
                "track-target-btn",
            )
            self.assertEqual(
                monitor._timecode_entry.objectName(), "timecode-entry"
            )
        finally:
            qInstallMessageHandler(previous)
            self.app.setStyleSheet("")
            for widget in widgets:
                self._close(widget)
        warnings = [m for m in messages if "Could not parse stylesheet" in m]
        self.assertEqual(warnings, [])

    def test_ruler_band_paints_accent_pixels(self):
        # Step 3.4: the In/Out band must actually render on the ruler.
        panel = self._panel()
        try:
            def _accent_px():
                img = panel.view.grab().toImage()
                count = 0
                for y in range(min(64, img.height())):
                    for x in range(img.width()):
                        c = img.pixelColor(x, y)
                        if (
                            c.blue() > 150
                            and c.blue() > c.red() + 50
                            and c.blue() > c.green() + 30
                        ):
                            count += 1
                return count

            self.app.processEvents()
            self.assertEqual(_accent_px(), 0)
            panel.set_in_out_range(500, 2000)
            self.app.processEvents()
            self.assertGreater(_accent_px(), 0)
            panel.set_in_out_range(None, None)
            self.app.processEvents()
            self.assertEqual(_accent_px(), 0)
        finally:
            self._close(panel)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestPhase3MainWindow(unittest.TestCase):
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

    def test_registry_bindings_all_have_handlers(self):
        handlers = self.window._shortcut_handlers
        for action in SHORTCUTS:
            self.assertIn(action.action_id, handlers, action.key)
        self.assertEqual(resolve_shortcut("J").action_id, "shuttle_reverse")
        self.assertEqual(resolve_shortcut("K").action_id, "shuttle_pause")
        self.assertEqual(resolve_shortcut("L").action_id, "shuttle_forward")
        self.assertEqual(resolve_shortcut("Ctrl+Y").action_id, "redo")

    def test_shuttle_shortcuts_drive_active_monitor(self):
        self.window._dispatch_binding(resolve_shortcut("L"))
        self.app.processEvents()
        self.assertEqual(self.window._monitor_panel.get_shuttle_rate(), 1.0)
        self.window._dispatch_binding(resolve_shortcut("L"))
        self.assertEqual(self.window._monitor_panel.get_shuttle_rate(), 2.0)
        self.window._dispatch_binding(resolve_shortcut("K"))
        self.assertEqual(self.window._monitor_panel.get_shuttle_rate(), 0.0)

    def test_shortcuts_dialog_generated_from_registry(self):
        from PySide6.QtWidgets import QMessageBox

        with mock.patch.object(
            QMessageBox, "information", return_value=None
        ) as info:
            self.window.show_keyboard_shortcuts()
        self.assertTrue(info.called)
        text = info.call_args[0][2]
        self.assertIn("Ctrl+Y:", text)
        self.assertIn("J:", text)
        self.assertIn("K:", text)
        self.assertIn("L:", text)
        self.assertIn("shuttle", text.lower())

    def test_sequence_export_data_includes_hidden_tracks(self):
        panel = self.window._timeline_panel
        clip = {
            "id": "exp_clip",
            "name": "a.mp4",
            "path": "",
            "duration": 2000,
            "in_point_ms": 0,
            "out_point_ms": 2000,
            "speed": 1.0,
        }
        self.assertIsNotNone(panel.add_clip_to_timeline(clip, 2, 0))
        panel.set_track_visibility(1, True)
        data = self.window._sequence_export_data()
        self.assertIsNotNone(data)
        self.assertEqual(data["hidden_tracks"], [1])

    def test_import_single_file_respects_targets(self):
        import tempfile

        panel = self.window._timeline_panel
        info = {
            "fps": 30.0,
            "duration": 2.0,
            "format": "mp4",
            "resolution": "1920x1080",
        }
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "one.mp4"
            first.write_bytes(b"fake")
            second = Path(tmp) / "two.mp4"
            second.write_bytes(b"fake")

            # V1 off: video stays bin-only, audio still appends to A1.
            panel._track_headers[1].target_btn.click()
            self.app.processEvents()
            self.assertIsNone(panel.video_target())
            with mock.patch(
                "src.ui.main_window.get_media_info", return_value=dict(info)
            ):
                self.window._import_single_file(first)
            tracks = sorted(
                int(c.clip_data["track_index"]) for c in panel._clips
            )
            self.assertEqual(tracks, [2])
            self.assertIn(
                "Video target off", self.window.status_bar.currentMessage()
            )

            # V1 back on: the next import appends video again.
            panel._track_headers[1].target_btn.click()
            self.app.processEvents()
            self.assertEqual(panel.video_target(), 1)
            with mock.patch(
                "src.ui.main_window.get_media_info", return_value=dict(info)
            ):
                self.window._import_single_file(second)
            tracks = sorted(
                int(c.clip_data["track_index"]) for c in panel._clips
            )
            self.assertEqual(tracks, [1, 2, 2])


if __name__ == "__main__":
    unittest.main()
