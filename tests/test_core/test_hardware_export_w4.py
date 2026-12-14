"""Phase W4: GPU hardware export — detection, quality flags, fallback.

Covers ``encoder_quality_args`` per codec, ``resolve_encoder("auto")``
selection with a mocked probe (plus probe caching), human-readable
status lines, sequence/utils command wiring for all four encoders,
runtime GPU->libx264 fallback (mocked runner), and real FFmpeg renders
on this machine's best encoder plus libx264.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from src.core import ffmpeg_capabilities as caps
from src.core.ffmpeg_capabilities import (
    clear_encoder_cache,
    encoder_quality_args,
    encoder_works,
    human_status_from_works,
    resolve_encoder,
)
from src.core.sequence_renderer import (
    SequenceRenderer,
    build_sequence_command,
    normalize_clips,
)

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"


def run(*args):
    result = subprocess.run(list(args), capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise AssertionError((result.stderr or result.stdout)[-1200:])
    return result.stdout.strip()


def video_clip(path, clip_id="v1"):
    return {
        "id": clip_id,
        "name": Path(str(path)).name,
        "path": str(path),
        "start": 0,
        "duration": 1000,
        "track_index": 0,
        "track_type": "video",
        "in_point_ms": 0,
        "out_point_ms": 1000,
        "fps": 10,
    }


TRACK_TYPES = {0: "video"}


def value_after(tokens, flag):
    return tokens[tokens.index(flag) + 1] if flag in tokens else None


class TestEncoderQualityArgs(unittest.TestCase):
    def test_nvenc_defaults_and_mappings(self):
        args = encoder_quality_args("h264_nvenc")
        self.assertEqual(args[0], "-preset")
        self.assertEqual(args[1], "p4")
        self.assertIn("-cq", args)
        self.assertEqual(value_after(args, "-cq"), "23")
        self.assertEqual(value_after(encoder_quality_args("h264_nvenc", crf=30), "-cq"), "30")
        self.assertEqual(value_after(encoder_quality_args("h264_nvenc", crf=99), "-cq"), "51")
        self.assertEqual(
            value_after(encoder_quality_args("h264_nvenc", preset="superfast"), "-preset"),
            "p2",
        )
        self.assertEqual(
            value_after(encoder_quality_args("h264_nvenc", preset="p6"), "-preset"), "p6"
        )
        args = encoder_quality_args("h264_nvenc", bitrate="5M", crf=30)
        self.assertEqual(value_after(args, "-b:v"), "5M")
        self.assertNotIn("-cq", args)

    def test_qsv_defaults_and_mappings(self):
        args = encoder_quality_args("h264_qsv")
        self.assertEqual(value_after(args, "-preset"), "medium")
        self.assertEqual(value_after(args, "-global_quality"), "23")
        self.assertEqual(
            value_after(encoder_quality_args("h264_qsv", crf=99), "-global_quality"), "51"
        )
        self.assertEqual(
            value_after(encoder_quality_args("h264_qsv", preset="ultrafast"), "-preset"),
            "veryfast",
        )
        args = encoder_quality_args("h264_qsv", bitrate="2M")
        self.assertEqual(value_after(args, "-b:v"), "2M")
        self.assertNotIn("-global_quality", args)

    def test_amf_defaults_and_mappings(self):
        args = encoder_quality_args("h264_amf")
        # AMF always gets an explicit -quality tier.
        self.assertEqual(value_after(args, "-quality"), "balanced")
        self.assertEqual(value_after(args, "-qp_i"), "23")
        self.assertEqual(value_after(args, "-qp_p"), "23")
        self.assertIn("cqp", args)
        args = encoder_quality_args("h264_amf", crf=18, preset="slow")
        self.assertEqual(value_after(args, "-quality"), "quality")
        self.assertEqual(value_after(args, "-qp_i"), "18")
        args = encoder_quality_args("h264_amf", bitrate="8M")
        self.assertEqual(value_after(args, "-b:v"), "8M")
        self.assertEqual(value_after(args, "-quality"), "balanced")
        self.assertNotIn("-qp_i", args)

    def test_non_hw_codecs_have_no_quality_args(self):
        self.assertEqual(encoder_quality_args("libx264"), [])
        self.assertEqual(encoder_quality_args("prores_ks", crf=10), [])


class TestHumanStatus(unittest.TestCase):
    def test_status_lines(self):
        self.assertEqual(
            human_status_from_works({"h264_amf": True}),
            "Available: AMD AMF (h264_amf)",
        )
        self.assertEqual(
            human_status_from_works({"h264_nvenc": True, "h264_amf": True}),
            "Available: NVIDIA NVENC (h264_nvenc)",
        )
        self.assertEqual(
            human_status_from_works({"h264_qsv": True}),
            "Available: Intel QuickSync (h264_qsv)",
        )
        self.assertEqual(human_status_from_works({}), "CPU Only (libx264)")
        self.assertEqual(
            human_status_from_works({"h264_nvenc": False}), "CPU Only (libx264)"
        )


class TestResolveAuto(unittest.TestCase):
    def setUp(self):
        clear_encoder_cache()

    def tearDown(self):
        clear_encoder_cache()

    def _fake(self, working):
        calls = []

        def fake_works(binary, name):
            calls.append(name)
            return name in working

        return calls, fake_works

    def test_auto_picks_best_verified_and_caches(self):
        calls, fake_works = self._fake({"h264_amf"})
        listed = {"h264_nvenc", "h264_qsv", "h264_amf", "libx264"}
        with mock.patch.object(caps, "encoder_works", fake_works), mock.patch.object(
            caps, "list_video_encoders", lambda binary: set(listed)
        ):
            encoder, note = resolve_encoder("ffmpeg", "auto")
            self.assertEqual(encoder, "h264_amf")
            self.assertIn("Auto selected", note)
            encoder, _note = resolve_encoder("ffmpeg", "auto")
            self.assertEqual(encoder, "h264_amf")
        # nvenc + qsv probed once, amf probed once, second resolve cached.
        self.assertEqual(len(calls), 3)

    def test_auto_without_gpu_falls_back_to_cpu(self):
        _calls, fake_works = self._fake(set())
        listed = {"h264_nvenc", "libx264"}
        with mock.patch.object(caps, "encoder_works", fake_works), mock.patch.object(
            caps, "list_video_encoders", lambda binary: set(listed)
        ):
            encoder, note = resolve_encoder("ffmpeg", "auto")
            self.assertEqual(encoder, "libx264")
            self.assertIn("Auto:", note)

    def test_auto_preference_order(self):
        _calls, fake_works = self._fake({"h264_qsv", "h264_amf"})
        listed = {"h264_qsv", "h264_amf", "libx264"}
        with mock.patch.object(caps, "encoder_works", fake_works), mock.patch.object(
            caps, "list_video_encoders", lambda binary: set(listed)
        ):
            encoder, _note = resolve_encoder("ffmpeg", "AUTO")
            self.assertEqual(encoder, "h264_qsv")

    def test_unspecified_request_unchanged_identity(self):
        with mock.patch.object(caps, "encoder_works", lambda b, n: True), mock.patch.object(
            caps, "list_video_encoders", lambda binary: {"libx264"}
        ):
            self.assertEqual(resolve_encoder("ffmpeg", None), ("libx264", ""))
            self.assertEqual(resolve_encoder("ffmpeg", "libx264"), ("libx264", ""))


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestCommandBuilders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.src = Path(cls._tmp.name) / "clip.mp4"
        run(
            FFMPEG, "-y", "-f", "lavfi", "-i",
            "testsrc2=size=128x96:rate=10:duration=1", "-t", "1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(cls.src),
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _command(self, options):
        usable, warnings = normalize_clips(
            [video_clip(self.src)], track_types=TRACK_TYPES
        )
        self.assertTrue(usable, warnings)
        command, _dur = build_sequence_command(
            usable, "out.mp4", fps=10, resolution="128x96", options=options
        )
        return command

    def test_nvenc_command(self):
        cmd = self._command({"codec": "h264_nvenc"})
        self.assertEqual(value_after(cmd, "-c:v"), "h264_nvenc")
        self.assertIn("-cq", cmd)
        self.assertNotIn("-crf", cmd)
        self.assertEqual(value_after(cmd, "-pix_fmt"), "yuv420p")

    def test_qsv_command(self):
        cmd = self._command({"codec": "h264_qsv", "crf": 28})
        self.assertEqual(value_after(cmd, "-c:v"), "h264_qsv")
        self.assertEqual(value_after(cmd, "-global_quality"), "28")
        self.assertNotIn("-crf", cmd)

    def test_amf_command(self):
        cmd = self._command({"codec": "h264_amf"})
        self.assertEqual(value_after(cmd, "-c:v"), "h264_amf")
        self.assertEqual(value_after(cmd, "-quality"), "balanced")
        self.assertIn("cqp", cmd)
        self.assertEqual(value_after(cmd, "-qp_i"), "23")

    def test_libx264_identity(self):
        plain = self._command({})
        explicit = self._command({"codec": "libx264"})
        self.assertEqual(plain, explicit)
        self.assertEqual(value_after(plain, "-c:v"), "libx264")
        self.assertEqual(value_after(plain, "-crf"), "23")


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestRuntimeFallback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.src = Path(cls._tmp.name) / "clip.mp4"
        run(
            FFMPEG, "-y", "-f", "lavfi", "-i",
            "testsrc2=size=128x96:rate=10:duration=1", "-t", "1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(cls.src),
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_sequence_renderer_retries_with_libx264(self):
        from src.core import sequence_renderer as seq

        calls = []

        def fake_run(command, target, **kwargs):
            calls.append(list(command))
            if len(calls) == 1:
                return SimpleNamespace(ok=False, message="GPU exploded", elapsed=0.01)
            self.assertEqual(value_after(command, "-c:v"), "libx264")
            return SimpleNamespace(
                ok=True,
                message="Timeline export completed successfully.",
                elapsed=0.02,
            )

        out = Path(self._tmp.name) / "fb_out.mp4"
        renderer = SequenceRenderer()
        clear_encoder_cache()
        with mock.patch.object(seq, "run_ffmpeg", fake_run), mock.patch.object(
            caps, "encoder_works", lambda b, n: True
        ):
            ok, message = renderer.render(
                [video_clip(self.src)], out, fps=10,
                resolution="128x96", track_types=TRACK_TYPES,
                options={"codec": "h264_amf"},
            )
        clear_encoder_cache()
        self.assertTrue(ok, message)
        self.assertEqual(len(calls), 2)
        self.assertEqual(value_after(calls[0], "-c:v"), "h264_amf")
        self.assertIn("automatically retried with libx264", message)

    def test_sequence_renderer_no_retry_when_cancelled(self):
        from src.core import sequence_renderer as seq

        calls = []

        def fake_run(command, target, **kwargs):
            calls.append(list(command))
            return SimpleNamespace(ok=False, message="GPU exploded", elapsed=0.01)

        out = Path(self._tmp.name) / "fb_cancel.mp4"
        renderer = SequenceRenderer()
        clear_encoder_cache()
        with mock.patch.object(seq, "run_ffmpeg", fake_run), mock.patch.object(
            caps, "encoder_works", lambda b, n: True
        ):
            ok, message = renderer.render(
                [video_clip(self.src)], out, fps=10,
                resolution="128x96", track_types=TRACK_TYPES,
                options={"codec": "h264_amf"},
                should_cancel=lambda: True,
            )
        clear_encoder_cache()
        self.assertFalse(ok)
        self.assertEqual(len(calls), 1)

    def test_export_kwargs_auto_defers_to_preset_codec(self):
        from src.core.render_presets import preset_to_export_settings
        from src.utils.ffmpeg import export_kwargs

        preset_codec = preset_to_export_settings("hevc_1080p")["codec"]
        kwargs = export_kwargs({"preset": "hevc_1080p", "codec": "auto"})
        self.assertEqual(kwargs.get("codec"), preset_codec)
        # An explicit encoder choice still wins over the preset.
        kwargs = export_kwargs({"preset": "hevc_1080p", "codec": "h264_amf"})
        self.assertEqual(kwargs.get("codec"), "h264_amf")
        # Without a preset, Auto is passed through for GPU resolution.
        kwargs = export_kwargs({"codec": "auto"})
        self.assertEqual(kwargs.get("codec"), "auto")

    def test_utils_exporter_retries_with_libx264(self):
        from src.utils import ffmpeg as ffmod

        calls = []

        def fake_run(command, target, **kwargs):
            calls.append(list(command))
            if len(calls) == 1:
                return SimpleNamespace(ok=False, message="GPU exploded", elapsed=0.01)
            return SimpleNamespace(
                ok=True, message="Export completed successfully.", elapsed=0.02
            )

        out = Path(self._tmp.name) / "util_out.mp4"
        exporter = ffmod.FFmpegExporter()
        clear_encoder_cache()
        with mock.patch.object(ffmod, "run_ffmpeg", fake_run), mock.patch.object(
            caps, "encoder_works", lambda b, n: True
        ):
            ok, message = exporter.export_video(
                self.src, out, resolution="128x96", fps=10,
                codec="h264_amf",
            )
        clear_encoder_cache()
        self.assertTrue(ok, message)
        self.assertEqual(len(calls), 2)
        self.assertEqual(value_after(calls[1], "-c:v"), "libx264")
        self.assertIn("automatically retried with libx264", message)


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestRealRenders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.src = Path(cls._tmp.name) / "clip.mp4"
        run(
            FFMPEG, "-y", "-f", "lavfi", "-i",
            "testsrc2=size=128x96:rate=10:duration=1", "-t", "1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(cls.src),
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _codec_name(self, path):
        out = run(
            FFPROBE, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(path),
        )
        return out.strip()

    def test_libx264_render(self):
        out = Path(self._tmp.name) / "cpu.mp4"
        ok, message = SequenceRenderer().render(
            [video_clip(self.src)], out, fps=10, resolution="128x96",
            track_types=TRACK_TYPES, options={"codec": "libx264"},
        )
        self.assertTrue(ok, message)
        self.assertEqual(self._codec_name(out), "h264")

    @unittest.skipUnless(
        encoder_works("ffmpeg", "h264_amf"), "h264_amf not usable here"
    )
    def test_amf_render(self):
        out = Path(self._tmp.name) / "amf.mp4"
        ok, message = SequenceRenderer().render(
            [video_clip(self.src)], out, fps=10, resolution="128x96",
            track_types=TRACK_TYPES, options={"codec": "h264_amf"},
        )
        self.assertTrue(ok, message)
        self.assertEqual(self._codec_name(out), "h264")

    def test_auto_render(self):
        out = Path(self._tmp.name) / "auto.mp4"
        ok, message = SequenceRenderer().render(
            [video_clip(self.src)], out, fps=10, resolution="128x96",
            track_types=TRACK_TYPES, options={"codec": "auto"},
        )
        self.assertTrue(ok, message)
        self.assertEqual(self._codec_name(out), "h264")


if __name__ == "__main__":
    unittest.main()
