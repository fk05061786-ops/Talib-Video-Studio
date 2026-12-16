"""Post-Phase-4 gap fixes: FFmpeg Source Monitor, hidden-track exclusion
in preview/export, and clip-level video fades from Effect Controls.

Core assertions are Qt-free where possible; the Source Monitor test runs
the real FFmpeg-backed preview engine offscreen (skipped without ffmpeg).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src.core.sequence_renderer import (  # noqa: E402
    build_sequence_command,
    normalize_clips,
)


def _tmp_media(directory: str, name: str) -> str:
    path = os.path.join(directory, name)
    with open(path, "wb") as handle:
        handle.write(b"x")
    return path


def _clip(cid, path, track=1, start=0, duration=3000, **extra):
    data = {
        "id": cid,
        "path": path,
        "track_index": track,
        "start": start,
        "duration": duration,
        "in_point_ms": 0,
        "out_point_ms": duration,
        "speed": 1.0,
    }
    data.update(extra)
    return data


class TestHiddenAndVideoFadesCore(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.visible = _tmp_media(self._tmp.name, "visible.mp4")
        self.hidden = _tmp_media(self._tmp.name, "hidden.mp4")

    def test_sequence_normalize_excludes_hidden_tracks(self):
        usable, warnings = normalize_clips(
            [
                _clip("vis", self.visible, track=1),
                _clip("hid", self.hidden, track=0),
            ],
            track_types={0: "video", 1: "video"},
            hidden_tracks=[0],
        )
        self.assertEqual([clip.id for clip in usable], ["vis"])
        self.assertTrue(any("hidden" in w for w in warnings))

    def test_sequence_command_omits_hidden_clip_input(self):
        usable, _warnings = normalize_clips(
            [
                _clip("vis", self.visible, track=1),
                _clip("hid", self.hidden, track=0),
            ],
            track_types={0: "video", 1: "video"},
            hidden_tracks=[0],
        )
        command, _duration = build_sequence_command(
            usable,
            os.path.join(self._tmp.name, "out.mp4"),
            audio_clips={"vis": True, "hid": True},
        )
        joined = " ".join(command)
        self.assertIn(self.visible, joined)
        self.assertNotIn(self.hidden, joined)

    def test_sequence_clip_level_video_fades(self):
        usable, _warnings = normalize_clips(
            [
                _clip(
                    "fx",
                    self.visible,
                    track=1,
                    fade_in_ms=1000,
                    fade_out_ms=500,
                )
            ],
            track_types={1: "video"},
        )
        self.assertEqual(len(usable), 1)
        self.assertEqual(usable[0].fade_in_ms, 1000)
        self.assertEqual(usable[0].fade_out_ms, 500)
        self.assertEqual(usable[0].audio_fade_in_ms, 1000)
        command, _duration = build_sequence_command(
            usable,
            os.path.join(self._tmp.name, "out.mp4"),
            audio_clips={"fx": True},
        )
        joined = " ".join(command)
        self.assertIn("fade=t=in:st=0.000:d=1.000", joined)
        self.assertIn("fade=t=out:st=2.500:d=0.500", joined)
        self.assertIn("afade=t=in:st=0:d=1.000", joined)

    def test_preview_command_hidden_and_video_fade(self):
        from src.core.preview_command import build_composed_preview_command
        from src.core.undo import TimelineState

        state = TimelineState(
            clips=[
                _clip("vis", self.visible, track=1, fade_in_ms=1000),
                _clip("hid", self.hidden, track=0),
            ],
            hidden_tracks=[0],
        )
        command = build_composed_preview_command(
            state,
            0,
            30,
            "320x240",
            "full",
            track_types={0: "video", 1: "video"},
            frame_limit=1,
        )
        joined = " ".join(command.argv)
        self.assertIn(self.visible, joined)
        self.assertNotIn(self.hidden, joined)
        self.assertIn("fade=t=in", joined)
        self.assertIn("d=1.000", joined)


FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


@unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg/ffprobe not on PATH")
class TestSourceMonitorFFmpeg(unittest.TestCase):
    """Source Monitor decodes real frames via the FFmpeg preview engine."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def _make_clip(self, directory: str) -> str:
        path = os.path.join(directory, "src.mp4")
        subprocess.run(
            [
                FFMPEG, "-y", "-v", "error",
                "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=30",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest", path,
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
        return path

    def test_source_monitor_shows_frames_and_seeks(self):
        import time

        from src.ui.panels.monitor import MonitorPanel

        with tempfile.TemporaryDirectory() as tmp:
            media = self._make_clip(tmp)
            panel = MonitorPanel(mode="source")
            panel.resize(640, 480)
            panel.show()
            self.app.processEvents()
            panel.connect_signals()
            try:
                player = panel._source_player
                self.assertIsNotNone(getattr(player, "engine", None))
                panel.set_ffmpeg_bins(FFMPEG, FFPROBE)
                panel.set_source_media(media)
                self.assertGreater(player.duration(), 2500)
                # Pump events until the decode worker delivers a frame
                # (QSignalSpy.wait proved unreliable with worker threads).
                deadline = time.monotonic() + 20.0
                while (
                    panel._source_video._image.isNull()
                    and time.monotonic() < deadline
                ):
                    self.app.processEvents()
                    time.sleep(0.1)
                self.assertFalse(
                    panel._source_video._image.isNull(),
                    "no frame decoded in 20s",
                )

                # Scrub/seek + frame stepping move the real playhead.
                panel.set_position(1500)
                self.assertEqual(panel._last_position, 1500)
                panel.step_frame(1)
                self.assertGreaterEqual(player.position(), 1500)

                # In/Out mark real ranges on the loaded media.
                panel.set_position(500)
                panel.set_in()
                panel.set_position(2000)
                panel.set_out()
                self.assertEqual(panel.in_out_range(), (500, 2000))

                # J/K/L shuttle state machine on the engine-backed player.
                self.assertEqual(panel.shuttle_step(1), 1.0)
                self.assertEqual(panel.shuttle_pause(), 0.0)
            finally:
                panel.close()
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
