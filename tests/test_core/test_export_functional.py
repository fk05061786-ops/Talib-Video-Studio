"""Tests for functional export: settings, command generation, errors, cancel."""

import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path

from src.core.proxy import build_proxy_command, generate_proxy

# Minimal Qt stub so the export worker module imports without PySide6.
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
    qt_package = types.ModuleType("PySide6")
    qt_package.QtCore = qt_core
    sys.modules["PySide6"] = qt_package
    sys.modules["PySide6.QtCore"] = qt_core

from src.utils.ffmpeg import (  # noqa: E402
    FFmpegExporter,
    export_kwargs,
    parse_ffmpeg_duration,
    parse_ffmpeg_progress,
)


POSIX_ONLY = unittest.skipIf(
    os.name == "nt", "requires a POSIX /bin/sh fake executable"
)


def scripted_binary(path: Path, body: str) -> Path:
    """Create a fake ffmpeg executable.

    *body* is Python code (cross-platform). The script receives sys.argv.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    py = path.with_suffix(".py")
    py.write_text(body, encoding="utf-8")
    if os.name == "nt":
        cmd = path.with_suffix(".cmd")
        cmd.write_text(
            f'@echo off\r\n"{sys.executable}" "{py}" %*\r\n', encoding="utf-8"
        )
        return cmd
    path.write_text(
        f"#!/bin/sh\nexec \"{sys.executable}\" \"{py}\" \"$@\"\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return path


class TestExportSettings(unittest.TestCase):
    def test_export_kwargs_maps_preset_and_controls(self):
        kwargs = export_kwargs(
            {
                "preset": "draft_720p",
                "resolution": "1280x720",
                "fps": 30,
                "speed": 1.5,
                "volume": 0.4,
                "grade": {"brightness": 0.1},
                "chroma": {"enabled": True},
                "text_style": {"text": "Title"},
                "encoder_preset": "veryfast",
            }
        )
        self.assertEqual(kwargs["speed"], 1.5)
        self.assertEqual(kwargs["volume"], 0.4)
        self.assertEqual(kwargs["video_bitrate"], "5M")
        self.assertEqual(kwargs["audio_bitrate"], "128k")
        self.assertEqual(kwargs["codec"], "libx264")
        self.assertEqual(kwargs["text_style"], {"text": "Title"})
        self.assertEqual(kwargs["grade"], {"brightness": 0.1})
        self.assertEqual(kwargs["encoder_preset"], "veryfast")

    def test_export_kwargs_defaults(self):
        self.assertEqual(export_kwargs({})["resolution"], "1920x1080")
        self.assertEqual(export_kwargs({})["fps"], 30)

    def test_build_command_all_controls(self):
        exporter = FFmpegExporter("ffmpeg")
        command = exporter.build_command(
            Path("in.mp4"),
            Path("out.mp4"),
            resolution="640x480",
            fps=25,
            speed=1.5,
            volume=0.5,
            fade_in=0.5,
            fade_out=1.0,
            brightness=0.1,
            contrast=1.2,
            saturation=1.3,
            opacity=0.8,
            scale=1.1,
            duration_sec=4.0,
            text_style={
                "text": "Hello", "position": "bottom", "size": 24,
                "color": "white", "font": "Sans", "bold": False,
                "outline": 0, "box": False, "start_sec": 0.5, "end_sec": 2.0,
            },
            grade={"vibrance": 0.2, "warmth": 0.1, "tint": -0.1},
            chroma={"enabled": True, "color": "blue", "similarity": 0.2, "blend": 0.05},
            encoder_preset="veryfast",
            video_bitrate="4M",
            audio_bitrate="192k",
        )
        vf = command[command.index("-vf") + 1]
        af = command[command.index("-af") + 1]
        self.assertIn("setpts=0.666", vf)
        self.assertIn("chromakey=color=0x0000FF", vf)
        self.assertIn("eq=brightness=0.1:contrast=1.2:saturation=1.3", vf)
        self.assertIn("vibrance=intensity=0.2", vf)
        self.assertIn("colorbalance=rm=0.1", vf)
        self.assertIn("drawtext=text='Hello'", vf)
        self.assertIn("enable='between(t,0.500,2.000)'", vf)
        self.assertIn("fade=in:0:12", vf)
        self.assertIn("scale=640:480", vf)
        self.assertIn("atempo=1.5", af)
        self.assertIn("volume=0.5", af)
        self.assertEqual(command[command.index("-preset") + 1], "veryfast")
        self.assertEqual(command[command.index("-b:v") + 1], "4M")
        self.assertEqual(command[command.index("-b:a") + 1], "192k")

    def test_bold_text_preset_uses_valid_drawtext_options(self):
        from src.core.text_styles import style_from_preset

        command = FFmpegExporter("ffmpeg").build_command(
            Path("in.mp4"),
            Path("out.mp4"),
            text_style=style_from_preset("title", "Hello").to_dict(),
        )
        vf = command[command.index("-vf") + 1]
        self.assertIn("drawtext=text='Hello'", vf)
        self.assertNotIn("fontweight", vf)

    def test_progress_parsing(self):
        self.assertEqual(
            parse_ffmpeg_duration("  Duration: 00:00:02.50, start: 0.0"), 2.5
        )
        progress = parse_ffmpeg_progress(
            "frame= 10 time=00:00:01.25 bitrate=1.0M", 5.0
        )
        self.assertIsNotNone(progress)
        self.assertEqual(progress[0], 25)
        self.assertIsNone(parse_ffmpeg_progress("no timing here", 5.0))


class TestPresetDrivenExport(unittest.TestCase):
    """The render preset must reach the FFmpeg command of both paths."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.dummy = self.root / "clip.mp4"
        self.dummy.write_bytes(b"video")

    def tearDown(self):
        self.temp.cleanup()

    def test_preset_settings_reach_the_timeline_command(self):
        from src.core.sequence_renderer import build_sequence_command, normalize_clips

        options = export_kwargs({"preset": "hevc_1080p"})
        self.assertEqual(options["codec"], "libx265")
        self.assertEqual(options["crf"], 21)
        self.assertEqual(options["encoder_preset"], "slow")
        clips = normalize_clips(
            [{"id": "a", "path": str(self.dummy), "start": 0, "duration": 1000}]
        )[0]
        command, _duration = build_sequence_command(
            clips,
            self.root / "out.mp4",
            options=options,
        )
        self.assertEqual(command[command.index("-c:v") + 1], "libx265")
        self.assertEqual(command[command.index("-crf") + 1], "21")
        self.assertEqual(command[command.index("-preset") + 1], "slow")
        self.assertEqual(command[command.index("-movflags") + 1], "+faststart")

    def test_bitrate_preset_uses_the_bitrate(self):
        from src.core.sequence_renderer import build_sequence_command, normalize_clips

        options = export_kwargs({"preset": "youtube_1080p"})
        clips = normalize_clips(
            [{"id": "a", "path": str(self.dummy), "start": 0, "duration": 1000}]
        )[0]
        command, _duration = build_sequence_command(
            clips,
            self.root / "out.mp4",
            options=options,
        )
        self.assertEqual(command[command.index("-b:v") + 1], "12M")

    def test_audio_only_command_has_no_video(self):
        command = FFmpegExporter("ffmpeg").build_command(
            Path("in.mp4"),
            Path("out.m4a"),
            audio_only=True,
            audio_codec="aac",
            audio_bitrate="192k",
        )
        self.assertNotIn("-vf", command)
        self.assertNotIn("-c:v", command)
        self.assertIn("-vn", command)
        self.assertEqual(command[command.index("-b:a") + 1], "192k")

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "real ffmpeg/ffprobe not installed on PATH",
    )
    def test_real_audio_only_export(self):
        import subprocess

        source = self.root / "source.mp4"
        output = self.root / "audio.m4a"
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi",
                "-i", "testsrc=duration=1:size=64x64:rate=10",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                "-shortest", str(source),
            ],
            capture_output=True,
            check=True,
        )
        exporter = FFmpegExporter(shutil.which("ffmpeg"))
        ok, message = exporter.export_video(
            source,
            output,
            audio_only=True,
            audio_codec="aac",
            audio_bitrate="192k",
        )
        self.assertTrue(ok, message)
        self.assertTrue(output.is_file())
        probe = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries",
                "stream=codec_type", "-of", "csv=p=0", str(output),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertNotIn("video", probe.stdout)


class TestExportExecution(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "in.mp4"
        self.source.write_bytes(b"video")
        self.output = self.root / "out.mp4"

    def tearDown(self):
        self.temp.cleanup()

    def test_missing_binary(self):
        exporter = FFmpegExporter(str(self.root / "missing_ffmpeg"))
        ok, message = exporter.export_video(self.source, self.output)
        self.assertFalse(ok)
        self.assertIn("not found", message)

    def test_ffmpeg_error_details_reported(self):
        binary = scripted_binary(
            self.root / "ffmpeg",
            "import sys\nsys.stderr.write('Error: invalid filter\\n')\nsys.exit(1)\n",
        )
        exporter = FFmpegExporter(str(binary))
        ok, message = exporter.export_video(self.source, self.output)
        self.assertFalse(ok)
        self.assertIn("invalid filter", message)

    def test_cancel_keeps_previous_output_and_leaves_no_part_file(self):
        binary = scripted_binary(
            self.root / "ffmpeg",
            "import sys, time\n"
            "sys.stderr.write('Duration: 00:00:02.00\\n')\n"
            "sys.stderr.write('frame= 1 time=00:00:00.50\\n')\n"
            "sys.stderr.flush()\n"
            "time.sleep(5)\n",
        )
        exporter = FFmpegExporter(str(binary))
        self.output.write_bytes(b"previous render")
        progress = []

        def cancel_after_first_line():
            return bool(progress)

        ok, message = exporter.export_video(
            self.source,
            self.output,
            duration_sec=2.0,
            on_progress=lambda pct, text: progress.append(pct),
            should_cancel=cancel_after_first_line,
        )
        self.assertFalse(ok)
        self.assertIn("cancelled", message.lower())
        self.assertEqual(self.output.read_bytes(), b"previous render")
        self.assertFalse((self.root / "out.part.mp4").exists())
        self.assertEqual(progress, [25])

    def test_failed_export_leaves_previous_output_untouched(self):
        binary = scripted_binary(
            self.root / "ffmpeg",
            "import sys\nsys.stderr.write('Error: invalid filter\\n')\nsys.exit(1)\n",
        )
        exporter = FFmpegExporter(str(binary))
        self.output.write_bytes(b"previous render")
        ok, message = exporter.export_video(self.source, self.output)
        self.assertFalse(ok)
        self.assertIn("invalid filter", message)
        self.assertEqual(self.output.read_bytes(), b"previous render")
        self.assertFalse((self.root / "out.part.mp4").exists())

    def test_proxy_generation_with_configured_binary(self):
        binary = scripted_binary(
            self.root / "ffmpeg",
            "import sys\n"
            "last = sys.argv[-1] if sys.argv else ''\n"
            "open(last, 'w', encoding='utf-8').write('proxy')\n",
        )
        command = build_proxy_command(
            self.source, self.root / "proxy.mp4", "960x540", str(binary)
        )
        self.assertEqual(command[0], str(binary))
        ok, message = generate_proxy(
            self.source, self.root / "proxy.mp4", "960x540", str(binary)
        )
        self.assertTrue(ok, message)
        self.assertTrue((self.root / "proxy.mp4").is_file())

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "real ffmpeg/ffprobe not installed on PATH",
    )
    def test_real_mp4_export(self):
        import subprocess

        source = self.root / "source.mp4"
        output = self.root / "rendered.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi",
                "-i", "testsrc=duration=1:size=160x120:rate=10",
                "-c:v", "libx264", "-preset", "ultrafast", str(source),
            ],
            capture_output=True,
            check=True,
        )
        exporter = FFmpegExporter(shutil.which("ffmpeg"))
        ok, message = exporter.export_video(
            source,
            output,
            **export_kwargs(
                {
                    "resolution": "320x240", "fps": 15, "speed": 1.0,
                    "grade": {"contrast": 1.1}, "preset": "draft_720p",
                }
            ),
        )
        self.assertTrue(ok, message)
        probe = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries",
                "stream=width,height", "-of", "csv=p=0", str(output),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(probe.stdout.strip().splitlines()[0], "320,240")


if __name__ == "__main__":
    unittest.main()
