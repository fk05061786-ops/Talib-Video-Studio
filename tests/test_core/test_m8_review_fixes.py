"""Regression tests for issues found in the M8 export-engine review."""
from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

# Minimal Qt stub so src.utils.ffmpeg imports without PySide6.
if "PySide6.QtCore" not in sys.modules:
    qt_core = types.ModuleType("PySide6.QtCore")

    class _QThread:
        def __init__(self, parent=None):
            pass

    class _Signal:
        def __init__(self, *args, **kwargs):
            pass

        def connect(self, *args, **kwargs):
            pass

        def emit(self, *args, **kwargs):
            pass

    qt_core.QThread = _QThread
    qt_core.Signal = _Signal
    _pyside = types.ModuleType("PySide6")
    _pyside.QtCore = qt_core
    sys.modules.setdefault("PySide6", _pyside)
    sys.modules["PySide6.QtCore"] = qt_core

from src.core.export_helpers import merge_export_settings, sequence_render_geometry
from src.core.ffmpeg_capabilities import resolve_encoder
from src.core.ffmpeg_runner import temp_output_path
from src.core.sequence_renderer import _atempo_filters
from src.core.text_styles import strip_fontweight
from src.utils.ffmpeg import FFmpegExporter


class TestStripFontweight(unittest.TestCase):
    def test_removes_trailing_bold(self):
        s = "drawtext=text='hi':fontcolor=white:fontsize=24:x=10:y=10:fontweight=bold"
        self.assertNotIn("fontweight", strip_fontweight(s))

    def test_removes_middle_bold(self):
        s = "drawtext=text='hi':fontsize=24:fontweight=bold:borderw=2:bordercolor=black"
        out = strip_fontweight(s)
        self.assertNotIn("fontweight", out)
        self.assertIn("borderw=2", out)


class TestMergeExportSettings(unittest.TestCase):
    def test_concrete_dialog_preset_resets_stale_keys(self):
        panel = {
            "preset": "custom",
            "audio_only": True,
            "crf": 21,
            "encoder_preset": "slow",
            "codec": "libx265",
            "video_bitrate": "99M",
            "audio_bitrate": "999k",
            "pixel_format": "rgba",
            "output_path": "/tmp/x.mp4",
        }
        dialog = {"preset": "youtube_1080p", "output_path": "/tmp/y.mp4"}
        merged = merge_export_settings(panel, dialog)
        self.assertEqual(merged["preset"], "youtube_1080p")
        self.assertNotIn("audio_only", merged)
        self.assertNotIn("crf", merged)
        self.assertNotIn("encoder_preset", merged)
        self.assertEqual(merged["codec"], "libx264")
        self.assertEqual(merged["video_bitrate"], "12M")
        self.assertEqual(merged["audio_bitrate"], "128k")
        self.assertEqual(merged["pixel_format"], "yuv420p")


class TestSequenceRenderGeometry(unittest.TestCase):
    def test_fractional_fps_preserved(self):
        res, fps = sequence_render_geometry({}, {"resolution": "1920x1080", "fps": 29.97})
        self.assertEqual(res, "1920x1080")
        self.assertAlmostEqual(fps, 29.97)

    def test_invalid_fps_falls_back(self):
        _, fps = sequence_render_geometry({}, {"fps": "not-a-number"})
        self.assertEqual(fps, 30.0)

    def test_nonpositive_fps_falls_back(self):
        _, fps = sequence_render_geometry({}, {"fps": 0})
        self.assertEqual(fps, 30.0)


class TestAtempo(unittest.TestCase):
    def test_chains_slow_speed(self):
        filters = _atempo_filters(0.2)
        self.assertTrue(filters)
        for f in filters:
            self.assertTrue(f.startswith("atempo="))
            val = float(f.split("=")[1])
            self.assertGreaterEqual(val, 0.5)
            self.assertLessEqual(val, 2.0)

    def test_guard_nonpositive(self):
        self.assertEqual(_atempo_filters(0), [])
        self.assertEqual(_atempo_filters(-1.0), [])


class TestTempOutputPath(unittest.TestCase):
    def test_no_suffix_uses_mp4(self):
        self.assertEqual(temp_output_path(Path("/tmp/out")), Path("/tmp/out.part.mp4"))

    def test_suffix_preserved(self):
        self.assertEqual(temp_output_path(Path("/tmp/out.webm")), Path("/tmp/out.part.webm"))


class TestResolveEncoder(unittest.TestCase):
    def test_unknown_nonhardware_falls_back_when_listed(self):
        with mock.patch(
            "src.core.ffmpeg_capabilities.list_video_encoders",
            return_value={"libx264", "aac"},
        ), mock.patch("src.core.ffmpeg_capabilities.encoder_works", return_value=True):
            enc, note = resolve_encoder("ffmpeg", "totally-bogus")
        self.assertEqual(enc, "libx264")
        self.assertIn("not available", note)

    def test_passthrough_only_when_cannot_list(self):
        with mock.patch(
            "src.core.ffmpeg_capabilities.list_video_encoders", return_value=set()
        ), mock.patch("src.core.ffmpeg_capabilities.encoder_works", return_value=True):
            enc, _ = resolve_encoder("ffmpeg", "libx264")
        self.assertEqual(enc, "libx264")


class TestOutputPathTypes(unittest.TestCase):
    def test_str_output_path_accepted(self):
        # Build a tiny real source; export should not crash on str output_path.
        try:
            ffmpeg = None
            from src.utils.packaging import resolve_binary

            ffmpeg = resolve_binary("ffmpeg", None)
        except Exception:
            ffmpeg = None
        if not ffmpeg:
            self.skipTest("FFmpeg not available")
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.mp4"
            # generate a tiny source
            import subprocess

            subprocess.run(
                [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                 "-f", "lavfi", "-i", "color=c=black:s=64x64:d=0.2",
                 "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=0.2",
                 "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                 str(src)],
                check=True,
            )
            out = str(Path(td) / "out.mp4")
            ok, msg = FFmpegExporter(ffmpeg).export_video(
                src, out, resolution="64x64", fps=5, duration_sec=0.2
            )
            self.assertTrue(ok, msg)
            self.assertTrue(Path(out).exists())


if __name__ == "__main__":
    unittest.main()
