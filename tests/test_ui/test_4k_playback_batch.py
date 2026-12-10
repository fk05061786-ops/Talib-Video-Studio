"""4K60 playback (auto scaled preview + frame-drop ring) and
multi-clip batch append to timeline.

Covers: core auto_preview_mode scaling math, PreviewEngine auto
mode (explicit choice sticks), bounded prefetch queue dropping
stale frames while playing, seek cancelling pending frames, the
Media Bin 'Add to Timeline' button/menu signalling selected clip
ids in row order, MainWindow sequential append onto V1+A1 in ONE
undoable operation, targets-off behaviour, and bulk import with
append-to-timeline.
"""

import os
import shutil
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False

_FAKE_INFO = {
    "duration": 2.0,
    "resolution": "1920x1080",
    "fps": 25.0,
    "format": "mp4",
}


def _make_clip(MediaClip, tmp, cid, name, duration=2.0):
    path = tmp / name
    path.write_bytes(b"fake-media")
    return MediaClip(
        id=cid,
        name=name,
        path=path,
        duration=duration,
        resolution="1920x1080",
        fps=25.0,
        format="mp4",
        size=path.stat().st_size,
        imported_at=datetime.now(),
    )


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class Test4KPlaybackBatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="talib_4kbatch_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers -------------------------------------------------------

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

    def _pump_import(self, window, timeout=10.0):
        deadline = time.monotonic() + timeout
        while getattr(window, "_import_pending", False) and (
            time.monotonic() < deadline
        ):
            self.app.processEvents()
            time.sleep(0.02)
        self.app.processEvents()

    def _add_project_clips(self, window, specs):
        from src.app.project import MediaClip

        clips = [
            _make_clip(MediaClip, self.tmp, cid, name, dur)
            for cid, name, dur in specs
        ]
        for clip in clips:
            window._project.add_clip(clip)
        window._media_bin_panel.set_clips(window._project.media_clips)
        self.app.processEvents()
        return clips

    # -- core scaling math ----------------------------------------------

    def test_auto_preview_mode_and_4k_dimensions(self):
        from src.core.preview_command import (
            auto_preview_mode,
            preview_dimensions,
        )

        self.assertEqual(auto_preview_mode("3840x2160"), "quarter")
        self.assertEqual(auto_preview_mode("1920x1080"), "half")
        self.assertEqual(auto_preview_mode("1280x720"), "full")
        self.assertEqual(auto_preview_mode("nonsense"), "full")
        self.assertEqual(
            preview_dimensions("3840x2160", "quarter"), (960, 540)
        )
        self.assertEqual(
            preview_dimensions("3840x2160", "half"), (1920, 1080)
        )

    # -- engine auto mode ------------------------------------------------

    def test_engine_auto_mode_and_explicit_sticks(self):
        from src.ui.preview_engine import PreviewEngine

        engine = PreviewEngine()
        try:
            # Default project resolution 1920x1080 -> auto half.
            self.assertEqual(engine.mode, "half")
            seen = []
            engine.mode_changed.connect(seen.append)
            engine.set_project(60, "3840x2160")
            self.assertEqual(engine.mode, "quarter")
            self.assertEqual(seen, ["quarter"])
            engine.set_mode("full")
            self.assertEqual(engine.mode, "full")
            self.assertEqual(seen, ["quarter", "full"])
            # Explicit choice survives later resolution changes.
            engine.set_project(60, "1920x1080")
            self.assertEqual(engine.mode, "full")
            self.assertEqual(seen, ["quarter", "full"])
        finally:
            engine.shutdown()

    # -- frame-drop ring --------------------------------------------------

    def test_frame_drop_ring_bounds_and_shows_newest(self):
        from src.core.timeline_ops import ms_from_frame
        from src.ui.preview_engine import PreviewEngine

        engine = PreviewEngine()
        try:
            displayed = []
            positions = []
            engine.frame_ready.connect(lambda _img: displayed.append(1))
            engine.position_changed.connect(positions.append)
            engine._playing = True
            engine._context = (0, 2, 2, "full", {})
            raw = b"\x00" * (2 * 2 * 3)
            gen = engine._generation
            for offset in range(10):
                engine._on_frame(gen, 0, gen, offset, raw)
            # Bounded prefetch: never more than the ring size.
            self.assertLessEqual(len(engine._pending), 3)
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
                if not engine._pending and not engine._display_timer.isActive():
                    break
            self.app.processEvents()
            self.assertGreaterEqual(len(displayed), 1)
            self.assertLess(len(displayed), 10)
            self.assertGreater(engine._dropped_frames, 0)
            self.assertEqual(positions[-1], ms_from_frame(9, engine._fps))
        finally:
            engine.shutdown()

    def test_seek_cancels_pending_frames(self):
        from src.ui.preview_engine import PreviewEngine

        engine = PreviewEngine()
        try:
            engine._playing = True
            engine._context = (0, 2, 2, "full", {})
            raw = b"\x00" * (2 * 2 * 3)
            gen = engine._generation
            for offset in range(3):
                engine._on_frame(gen, 0, gen, offset, raw)
            self.assertTrue(engine._pending)
            engine.seek(0)
            self.assertFalse(engine._pending)
            self.assertFalse(engine._display_timer.isActive())
        finally:
            engine.shutdown()

    # -- Media Bin batch signal ------------------------------------------

    def test_bin_add_to_timeline_button_and_menu(self):
        window = self._window()
        try:
            clips = self._add_project_clips(
                window,
                [("m1", "a.mp4", 2.0), ("m2", "b.mp4", 2.0), ("m3", "c.mp4", 2.0)],
            )
            panel = window._media_bin_panel
            emitted = []
            panel.add_clips_to_timeline_requested.connect(emitted.append)
            lst = panel._clip_list
            lst.setCurrentItem(lst.item(0))
            lst.item(0).setSelected(True)
            lst.item(2).setSelected(True)
            self.app.processEvents()
            self.assertTrue(panel._add_timeline_btn.isEnabled())
            panel._add_timeline_btn.click()
            self.assertEqual(emitted, [["m1", "m3"]])

            menu = panel._build_clip_menu(
                clips[0], panel.get_selected_clips()
            )
            texts = [a.text() for a in menu.actions() if not a.isSeparator()]
            self.assertIn("Add to Timeline (2 clips)", texts)
        finally:
            self._close(window)

    # -- MainWindow sequential append, one undo --------------------------

    def test_batch_append_sequential_single_undo(self):
        window = self._window()
        try:
            self._add_project_clips(
                window,
                [("m1", "a.mp4", 2.0), ("m2", "b.mp4", 3.0), ("m3", "c.mp4", 1.0)],
            )
            panel = window._timeline_panel
            window._on_add_clips_to_timeline_requested(["m1", "m2", "m3"])
            self.app.processEvents()
            state = panel.snapshot()
            clips = list(state.clips)
            self.assertEqual(len(clips), 6)
            video = sorted(
                c["start"] for c in clips if int(c["track_index"]) == 1
            )
            audio = sorted(
                c["start"] for c in clips if int(c["track_index"]) == 2
            )
            self.assertEqual(video, [0, 2000, 5000])
            self.assertEqual(audio, [0, 2000, 5000])
            # ONE undo removes the whole batch.
            panel.undo()
            self.app.processEvents()
            self.assertEqual(len(list(panel.snapshot().clips)), 0)
        finally:
            self._close(window)

    def test_batch_append_respects_video_target_off(self):
        window = self._window()
        try:
            self._add_project_clips(window, [("m1", "a.mp4", 2.0)])
            panel = window._timeline_panel
            # Uncheck the active V1 target -> video target off.
            panel._track_headers[1].target_btn.click()
            self.app.processEvents()
            self.assertIsNone(panel.video_target())
            window._on_add_clips_to_timeline_requested(["m1"])
            self.app.processEvents()
            clips = list(panel.snapshot().clips)
            self.assertEqual(len(clips), 1)
            self.assertEqual(int(clips[0]["track_index"]), 2)
        finally:
            self._close(window)

    # -- bulk import with append ------------------------------------------

    def test_bulk_import_append_to_timeline(self):
        from src.ui import main_window as mw_module

        window = self._window()
        try:
            f1 = self.tmp / "one.mp4"
            f2 = self.tmp / "two.mp4"
            f1.write_bytes(b"fake-one")
            f2.write_bytes(b"fake-two")
            with patch.object(
                mw_module,
                "get_media_info",
                side_effect=lambda p: dict(_FAKE_INFO),
            ), patch.object(
                window._video_player, "load_media", return_value=None
            ):
                window._start_bulk_import(
                    [str(f1), str(f2)], append_to_timeline=True
                )
                self._pump_import(window)
            self.assertFalse(window._import_pending)
            self.assertEqual(len(window._project.media_clips), 2)
            clips = list(window._timeline_panel.snapshot().clips)
            self.assertEqual(len(clips), 4)
            video = sorted(
                c["start"] for c in clips if int(c["track_index"]) == 1
            )
            self.assertEqual(video, [0, 2000])
            message = window.statusBar().currentMessage()
            self.assertIn("Imported 2, skipped 0", message)
            self.assertIn("; added 4 to timeline", message)
        finally:
            self._close(window)


if __name__ == "__main__":
    unittest.main()
