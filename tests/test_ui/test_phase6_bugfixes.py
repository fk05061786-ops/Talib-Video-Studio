"""Phase 6 cross-audit follow-up fixes (2026-12-13).

Covers three confirmed defects measured on the real EXE:
1. PreviewEngine FPS resync: a 100 fps sequence in a 30 fps project must
   make the engine adopt 100 fps (position emit + pacing), instead of
   converting frames with the stale startup fps (x3.33 position jump).
2. Window title after Save/Save As/Open shows '<stem>.tvs — Talib Video
   Studio' (no stuck 'Untitled Project', dirty '*' cleared).
3. Source Monitor FFmpeg transport: load syncs engine fps, Frame >
   advances one frame at the media fps, scrubber seeks, Play advances.
"""

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

_REPO = Path(__file__).resolve().parents[2]


def _app():
    return QApplication.instance() or QApplication([])


def _pump(seconds: float) -> None:
    app = _app()
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def _pump_until(predicate, timeout: float = 10.0, interval: float = 0.05) -> bool:
    app = _app()
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if predicate():
            return True
        time.sleep(interval)
    app.processEvents()
    return bool(predicate())


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                   "ffmpeg/ffprobe not on PATH")
class TestPreviewEngineFpsAdoption(unittest.TestCase):
    """Engine adopts the sequence fps instead of the stale startup fps."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        clip = Path(cls._tmp.name) / "engine100.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error",
             "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=100",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-shortest", str(clip)],
            check=True, capture_output=True, timeout=120,
        )
        cls.clip = clip

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_engine_adopts_100fps_sequence(self):
        _app()
        from src.ui.preview_engine import PreviewEngine

        engine = PreviewEngine()
        self.assertEqual(engine.fps, 30.0)
        emitted = []
        engine.position_changed.connect(emitted.append)
        clip = str(self.clip)

        def provider():
            return {
                "clips": [{
                    "id": "c1", "path": clip, "start_ms": 0, "duration": 2000,
                    "track_index": 0, "in_point_ms": 0, "out_point_ms": 2000,
                    "speed": 1.0,
                }],
                "transitions": [],
                "fps": 100.0,
                "resolution": "1920x1080",
                "track_types": {0: "video"},
            }

        engine.set_state_provider(provider)
        try:
            engine.seek(400)
            _pump(2.0)
            self.assertEqual(engine.fps, 100.0)
            # 400 frames at 100 fps == 4000 ms (stale 30 fps would emit 13333).
            self.assertTrue(emitted, "position_changed never emitted")
            self.assertLessEqual(emitted[-1], 4000)
        finally:
            engine.pause()
            engine.deleteLater()
            _pump(0.2)


class TestWindowTitleAfterSave(unittest.TestCase):
    def setUp(self):
        _app()
        from src.ui.main_window import MainWindow

        self.window = MainWindow(config={})
        self.window.show()
        _pump(0.3)

    def tearDown(self):
        self.window._dirty = False
        self.window.close()
        self.window.deleteLater()
        _pump(0.2)

    def test_title_updates_after_saving_new_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "My_Show.tvs"
            self.assertTrue(self.window._write_project(target, update_path=True))
            title = self.window.windowTitle()
            self.assertEqual(title, "My_Show.tvs — Talib Video Studio")
            self.assertNotIn("Untitled", title)
            self.assertFalse(title.startswith("*"))
            self.assertEqual(self.window._project.name, "My_Show")
            # Dirty again: '*' prefix on the same stem title.
            self.window.mark_dirty()
            self.assertTrue(self.window.windowTitle().startswith("*My_Show.tvs"))
            self.window.clear_dirty()
            self.assertEqual(
                self.window.windowTitle(), "My_Show.tvs — Talib Video Studio"
            )


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "ffmpeg/ffprobe not on PATH",
)
class TestSourceMonitorTransport(unittest.TestCase):
    """_FFmpegSourcePlayer load + Frame > + scrubber + Play (100 fps clip)."""

    @classmethod
    def setUpClass(cls):
        _app()
        cls._tmp = tempfile.TemporaryDirectory()
        cls.clip = Path(cls._tmp.name) / "src100.mp4"
        ffmpeg = shutil.which("ffmpeg")
        subprocess.run(
            [
                ffmpeg, "-y", "-v", "error",
                "-f", "lavfi", "-i", "testsrc=duration=4:size=320x240:rate=100",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest", str(cls.clip),
            ],
            check=True,
            timeout=120,
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        _app()
        from src.ui.panels.monitor import MonitorPanel

        self.panel = MonitorPanel(mode="source")
        self.panel.resize(720, 520)
        self.panel.show()
        # BasePanel.__init__ already ran connect_signals(); do not re-call.
        self.panel.set_ffmpeg_bins(shutil.which("ffmpeg"), shutil.which("ffprobe"))
        _pump(0.3)

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        _pump(0.2)

    def test_load_frame_scrubber_play(self):
        panel = self.panel
        player = panel._source_player
        panel.set_source_media(str(self.clip))
        ok = _pump_until(lambda: panel._source_video._image is not None, timeout=20.0)
        self.assertTrue(ok, "source frame never arrived after load")
        _pump(0.5)
        self.assertGreater(player.duration(), 2500)
        # Engine fps synced to the media fps on load (was stuck at 30).
        self.assertEqual(player.engine.fps, 100.0)
        self.assertTrue(panel._scrubber.maximum() >= 2500)

        # Frame > advances exactly one frame at 100 fps (10 ms).
        panel._step_fwd_btn.click()
        self.assertTrue(
            _pump_until(lambda: player.position() >= 10, timeout=5.0),
            f"Frame> did not advance, position={player.position()}",
        )
        self.assertLessEqual(player.position(), 20)

        # Scrubber seeks.
        panel._scrubber.setValue(1500)
        self.assertTrue(
            _pump_until(lambda: 1400 <= player.position() <= 1600, timeout=5.0),
            f"scrubber did not seek, position={player.position()}",
        )

        # Play advances in (approximately) real time, then pause stops it.
        panel.set_position(0)
        _pump(0.5)
        panel._play_btn.click()
        advanced = _pump_until(lambda: player.position() >= 500, timeout=3.0)
        self.assertTrue(
            advanced, f"Play did not advance, position={player.position()}"
        )
        panel._pause_btn.click()
        _pump(0.3)
        settled = player.position()
        _pump(0.6)
        self.assertLessEqual(
            abs(player.position() - settled),
            60,
            "position kept moving after Pause",
        )


if __name__ == "__main__":
    unittest.main()
