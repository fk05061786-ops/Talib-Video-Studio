"""M9 regression tests for Phase-1 review-finding fixes."""
from __future__ import annotations

import math
import tempfile
import threading
import types
import unittest
import warnings
from pathlib import Path
from unittest import mock

from src.core.export_helpers import EXPORT_GUARD, ExportGuard, sequence_render_geometry
from src.core.ffmpeg_capabilities import (
    clear_encoder_cache,
    encoder_works,
    list_video_encoders,
    resolve_encoder,
)
from src.core.ffmpeg_runner import (
    _output_equals_input,
    _output_index,
    temp_output_path,
)
from src.core.media_probe import has_audio
from src.core.render_presets import preset_to_export_settings
from src.core.sequence_renderer import _atempo_filters, normalize_clips
from src.core.text_styles import build_drawtext, strip_fontweight
from src.core.preview_command import _drawtext_filter
from src.core.text_styles import TextStyle


class TestExportGuardThreadSafe(unittest.TestCase):
    def test_only_one_thread_acquires(self):
        g = ExportGuard()
        results = []
        lock = threading.Lock()

        def worker():
            ok = g.acquire()
            with lock:
                results.append(ok)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(1 for r in results if r), 1)
        self.assertTrue(g.active)
        g.release()
        self.assertFalse(g.active)

    def test_release_idempotent(self):
        g = ExportGuard()
        g.acquire()
        g.release()
        g.release()
        self.assertFalse(g.active)
        self.assertTrue(g.acquire())


class TestOutputIndex(unittest.TestCase):
    def test_last_match_preferred(self):
        out = "/tmp/out.mp4"
        cmd = ["ffmpeg", "-i", out, "-c", "copy", out]
        self.assertEqual(_output_index(cmd, Path(out)), len(cmd) - 1)

    def test_output_equals_input(self):
        out = "/tmp/out.mp4"
        self.assertTrue(_output_equals_input(["ffmpeg", "-i", out, out], Path(out)))
        self.assertFalse(_output_equals_input(["ffmpeg", "-i", "/tmp/in.mp4", out], Path(out)))


class TestNaNInvalid(unittest.TestCase):
    def test_atempo_nan_guard(self):
        self.assertEqual(_atempo_filters(float("nan")), [])
        self.assertEqual(_atempo_filters(float("inf")), [])

    def test_sequence_geometry_nan_fps(self):
        _, fps = sequence_render_geometry({}, {"fps": float("nan")})
        self.assertEqual(fps, 30.0)
        self.assertTrue(math.isfinite(fps))

    def test_sequence_geometry_invalid_fps_string(self):
        _, fps = sequence_render_geometry({}, {"fps": "abc"})
        self.assertEqual(fps, 30.0)


class TestTempOutputPathEdges(unittest.TestCase):
    def test_no_suffix(self):
        self.assertEqual(temp_output_path(Path("/tmp/out")), Path("/tmp/out.part.mp4"))

    def test_trailing_dot(self):
        p = temp_output_path(Path("/tmp/out."))
        self.assertTrue(p.name.endswith(".part.mp4"))
        self.assertNotIn("..", p.name)

    def test_suffix_preserved(self):
        self.assertEqual(temp_output_path(Path("/tmp/out.mov")), Path("/tmp/out.part.mov"))

    def test_dotfile_stem(self):
        p = temp_output_path(Path("/tmp/.mp4"))
        self.assertTrue(p.name.endswith(".part.mp4"))


class TestEncoderCache(unittest.TestCase):
    def test_clear_encoder_cache_calls_clear(self):
        with mock.patch.object(list_video_encoders, "cache_clear") as lc, \
             mock.patch.object(encoder_works, "cache_clear") as ec:
            clear_encoder_cache()
        lc.assert_called_once()
        ec.assert_called_once()

    def test_resolve_encoder_verifies_software(self):
        with mock.patch(
            "src.core.ffmpeg_capabilities.list_video_encoders", return_value={"libx264"}
        ), mock.patch("src.core.ffmpeg_capabilities.encoder_works", return_value=True):
            enc, _ = resolve_encoder("ffmpeg", "libx264")
        self.assertEqual(enc, "libx264")


class TestNormalizeClipsSpanOnly(unittest.TestCase):
    def test_span_only_clip_kept(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "c.mp4"
            src.write_bytes(b"x")
            clips, _warnings = normalize_clips(
                [{
                    "id": "a", "path": str(src),
                    "start": 0, "in_point_ms": 1000, "out_point_ms": 3000,
                    # no duration / duration_ms
                }],
            )
            self.assertEqual(len(clips), 1)
            self.assertEqual(clips[0].in_ms, 1000)
            self.assertEqual(clips[0].out_ms, 3000)


class TestFfprobeContract(unittest.TestCase):
    def test_probe_failure_warns_and_false(self):
        from src.core.media_probe import _has_audio_cached
        _has_audio_cached.cache_clear()
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            ok = has_audio("/definitely/not/here.mp4", "/definitely/not/ffprobe")
        self.assertFalse(ok)
        self.assertTrue(any(issubclass(x.category, RuntimeWarning) for x in w))


class TestFontweight(unittest.TestCase):
    def test_strip_fontweight(self):
        s = build_drawtext(TextStyle(text="hi", bold=True))
        self.assertIn("fontweight=bold", s)
        self.assertNotIn("fontweight", strip_fontweight(s))

    def test_preview_style_filter_no_fontweight(self):
        f = _drawtext_filter(TextStyle(text="hi", bold=True))
        self.assertNotIn("fontweight", f)

    def test_raw_drawtext_not_fontweight(self):
        # raw text_overlay is escaped separately; just assert strip helper
        self.assertEqual(strip_fontweight("drawtext=x:fontweight=bold"), "drawtext=x")


class TestFractionalFps(unittest.TestCase):
    def test_fractional_preserved(self):
        _, fps = sequence_render_geometry({}, {"fps": 29.97})
        self.assertAlmostEqual(fps, 29.97)
        _, fps = sequence_render_geometry({}, {"fps": 23.976})
        self.assertAlmostEqual(fps, 23.976)


class TestProResIntermediate(unittest.TestCase):
    def test_preset_shape(self):
        p = preset_to_export_settings("prores_intermediate")
        self.assertIsNotNone(p)
        assert p is not None
        self.assertEqual(p["codec"], "prores_ks")
        self.assertEqual(p["container"], "mov")
        self.assertEqual(p["pixel_format"], "yuv422p10le")
        self.assertEqual(p["audio_codec"], "pcm_s16le")
        self.assertIsNone(p.get("crf"))  # no H.264 CRF for ProRes
        self.assertEqual(p["video_bitrate"], "")


if __name__ == "__main__":
    unittest.main()
