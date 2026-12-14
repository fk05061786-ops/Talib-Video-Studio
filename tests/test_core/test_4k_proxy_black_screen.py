"""4K / HEVC / 10-bit: stream probing, auto-proxy triggers, proxy output.

Scratch media only: every clip here is generated inside a TemporaryDirectory
with lavfi and deleted afterwards. Original user media is never touched.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock


def _find_bin(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    bundled = (
        Path(__file__).resolve().parents[2]
        / "dist"
        / "TalibVideoStudio"
        / "_internal"
        / "bin"
        / f"{name}.exe"
    )
    return str(bundled) if bundled.is_file() else None


FFMPEG = _find_bin("ffmpeg")
FFPROBE = _find_bin("ffprobe")
HAS_FFMPEG = bool(FFMPEG and FFPROBE)


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(args), capture_output=True, text=True, check=False, timeout=300
    )


def _has_encoder(encoder: str) -> bool:
    if not FFMPEG:
        return False
    result = _run(FFMPEG, "-hide_banner", "-encoders")
    return encoder in (result.stdout or "")


def _make_hevc10_clip(path: Path) -> None:
    """Scratch MP4: HEVC, yuv420p10le, with an AAC audio stream."""
    result = _run(
        FFMPEG, "-y",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=1",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=1",
        "-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p10le",
        "-c:a", "aac", "-shortest", str(path),
    )
    if result.returncode != 0:
        raise AssertionError((result.stderr or "")[-1200:])


def _make_audio_only(path: Path) -> None:
    result = _run(
        FFMPEG, "-y",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=1",
        "-c:a", "aac", str(path),
    )
    if result.returncode != 0:
        raise AssertionError((result.stderr or "")[-1200:])


class TestNeedsProxyMatrix(unittest.TestCase):
    def test_4k_h264_needs_proxy(self):
        self.assertTrue(needs_proxy_ctx(
            {"width": 3840, "height": 2160, "video_codec": "h264",
             "pix_fmt": "yuv420p", "bit_rate": 20_000_000}))

    def test_hevc_1080p_needs_proxy(self):
        self.assertTrue(needs_proxy_ctx(
            {"width": 1920, "height": 1080, "video_codec": "hevc",
             "pix_fmt": "yuv420p", "bit_rate": 8_000_000}))

    def test_h265_vp9_av1_need_proxy(self):
        for codec in ("h265", "vp9", "av1"):
            self.assertTrue(needs_proxy_ctx(
                {"video_codec": codec}), codec)

    def test_10bit_pix_fmt_needs_proxy(self):
        for pix in ("yuv420p10le", "p010le", "yuv422p10le"):
            self.assertTrue(needs_proxy_ctx(
                {"width": 1280, "height": 720, "video_codec": "h264",
                 "pix_fmt": pix}), pix)

    def test_high_bitrate_needs_proxy(self):
        self.assertTrue(needs_proxy_ctx(
            {"width": 1920, "height": 1080, "video_codec": "h264",
             "pix_fmt": "yuv420p", "bit_rate": 30_000_000}))

    def test_clean_1080p_h264_no_proxy(self):
        self.assertFalse(needs_proxy_ctx(
            {"width": 1920, "height": 1080, "video_codec": "h264",
             "pix_fmt": "yuv420p", "bit_rate": 8_000_000}))

    def test_unknown_and_none_no_proxy(self):
        self.assertFalse(needs_proxy_ctx(None))
        self.assertFalse(needs_proxy_ctx({}))

    def test_resolution_string_dims(self):
        self.assertTrue(needs_proxy_ctx(
            {"resolution": "3840x2160", "video_codec": "h264"}))

    def test_object_like_info(self):
        class Info:
            width, height = 3840, 2160
            video_codec, pix_fmt, bit_rate = "h264", "yuv420p", 1_000_000
        self.assertTrue(needs_proxy_ctx(Info()))

    def test_choose_resolution(self):
        self.assertEqual(choose_proxy_resolution_ctx(
            {"width": 3840, "height": 2160}), "1280x720")
        self.assertEqual(choose_proxy_resolution_ctx(
            {"width": 2560, "height": 1440}), "1280x720")
        self.assertEqual(choose_proxy_resolution_ctx(
            {"width": 1920, "height": 1080}), "960x540")
        self.assertEqual(choose_proxy_resolution_ctx(None), "960x540")

    def test_build_command_forces_yuv420p_and_keeps_output_last(self):
        from src.core.proxy import build_proxy_command

        cmd = build_proxy_command("in.mp4", "out.mp4", "960x540", "ffmpeg")
        self.assertIn("scale=960:540", cmd)
        self.assertIn("-pix_fmt", cmd)
        self.assertEqual(cmd[cmd.index("-pix_fmt") + 1], "yuv420p")
        self.assertEqual(cmd[-1], "out.mp4")

    def test_default_proxy_dir_is_under_localappdata_cache(self):
        from src.core.proxy import default_proxy_dir

        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": directory}):
                result = default_proxy_dir()
            self.assertEqual(
                result,
                Path(directory) / "TalibVideoStudio" / "cache" / "proxies",
            )


def needs_proxy_ctx(info):
    from src.core.proxy import needs_proxy

    return needs_proxy(info)


def choose_proxy_resolution_ctx(info):
    from src.core.proxy import choose_proxy_resolution

    return choose_proxy_resolution(info)


class TestMediaClipStreamFields(unittest.TestCase):
    def test_defaults_are_legacy_safe(self):
        from src.app.project import MediaClip

        clip = MediaClip(
            id="m1", name="a.mp4", path=Path("a.mp4"), duration=1.0,
            resolution="1920x1080", fps=30.0, format="mp4", size=1,
            imported_at=datetime.now(),
        )
        self.assertTrue(clip.has_video)
        self.assertTrue(clip.has_audio)
        self.assertEqual(clip.video_codec, "")
        self.assertEqual(clip.bit_rate, 0)

    def test_old_dict_without_stream_fields_loads(self):
        from src.app.project import MediaClip

        old = {
            "id": "m1", "name": "a.mp4", "path": "a.mp4", "duration": 1.0,
            "resolution": "1920x1080", "fps": 30.0, "format": "mp4",
            "size": 1, "imported_at": datetime.now().isoformat(),
            "display_name": "", "bin_id": None,
        }
        clip = MediaClip.from_dict(dict(old))
        self.assertTrue(clip.has_video)
        self.assertTrue(clip.has_audio)


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not available")
class TestScratchStreamProbing(unittest.TestCase):
    """Real ffprobe against scratch-generated HEVC-10 and audio-only files."""

    @classmethod
    def setUpClass(cls):
        if not _has_encoder("libx265"):
            raise unittest.SkipTest("libx265 encoder not available")
        cls._tmp = tempfile.TemporaryDirectory(prefix="fourk_probe_")
        cls.dir = Path(cls._tmp.name)
        cls.hevc = cls.dir / "hevc10.mp4"
        _make_hevc10_clip(cls.hevc)
        cls.audio = cls.dir / "tone.m4a"
        _make_audio_only(cls.audio)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_hevc10_has_video_and_audio(self):
        from src.core.media import get_media_info

        info = get_media_info(str(self.hevc))
        self.assertTrue(info["has_video"], info)
        self.assertTrue(info["has_audio"], info)
        self.assertEqual(info["video_codec"], "hevc")
        self.assertIn("10", info["pix_fmt"])
        self.assertGreater(info["width"], 0)
        self.assertGreater(info["duration"], 0)
        self.assertTrue(needs_proxy_ctx(info))

    def test_audio_only_has_no_video(self):
        from src.core.media import get_media_info

        info = get_media_info(str(self.audio))
        self.assertFalse(info["has_video"], info)
        self.assertTrue(info["has_audio"], info)
        self.assertEqual(info["resolution"], "")

    def test_probe_helpers(self):
        from src.core.media_probe import has_audio, has_video

        self.assertTrue(has_video(str(self.hevc), FFPROBE))
        self.assertTrue(has_audio(str(self.hevc), FFPROBE))
        self.assertFalse(has_video(str(self.audio), FFPROBE))
        self.assertTrue(has_audio(str(self.audio), FFPROBE))

    def test_proxy_generation_h264_yuv420p_in_cache(self):
        from src.core.media import get_media_info
        from src.core.proxy import cache_proxy_path_for, generate_proxy

        with tempfile.TemporaryDirectory(prefix="fourk_cache_") as directory:
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": directory}):
                output = cache_proxy_path_for(self.hevc)
                self.assertTrue(
                    str(output).startswith(directory), str(output))
                self.assertIn("cache", output.parts)
                ok, message = generate_proxy(
                    self.hevc, output, "960x540", FFMPEG)
                self.assertTrue(ok, message)
                self.assertTrue(output.is_file())
                # Original scratch file untouched (read-only use).
                self.assertTrue(self.hevc.is_file())
                info = get_media_info(str(output))
                self.assertEqual(info["video_codec"], "h264", info)
                self.assertEqual(info["pix_fmt"], "yuv420p", info)
                self.assertTrue(info["has_video"])


if __name__ == "__main__":
    unittest.main()
