"""Tests for the Qt-free FFmpeg runner: atomic output, cancel, diagnostics."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.core.ffmpeg_runner import (
    estimate_eta,
    format_elapsed,
    format_progress_status,
    parse_ffmpeg_duration,
    parse_ffmpeg_progress,
    run_ffmpeg,
    temp_output_path,
)

HAS_FFMPEG = bool(shutil.which("ffmpeg"))
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"


POSIX_ONLY = unittest.skipIf(
    os.name == "nt", "requires a POSIX /bin/sh fake executable"
)


def scripted_binary(path: Path, body: str) -> Path:
    path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    path.chmod(0o755)
    return path


class TestProgressHelpers(unittest.TestCase):
    def test_format_elapsed(self):
        self.assertEqual(format_elapsed(0), "0:00")
        self.assertEqual(format_elapsed(9.9), "0:09")
        self.assertEqual(format_elapsed(65), "1:05")
        self.assertEqual(format_elapsed(3661), "61:01")

    def test_estimate_eta(self):
        self.assertIsNone(estimate_eta(0, 10))
        self.assertIsNone(estimate_eta(100, 10))
        self.assertIsNone(estimate_eta(50, 0))
        self.assertAlmostEqual(estimate_eta(50, 10), 10.0)

    def test_parse_duration_and_progress(self):
        self.assertEqual(parse_ffmpeg_duration("Duration: 00:00:02.50,"), 2.5)
        self.assertIsNone(parse_ffmpeg_duration("no duration"))
        percent, _line = parse_ffmpeg_progress(
            "frame= 10 time=00:00:01.25 bitrate=1.0M", 5.0
        )
        self.assertEqual(percent, 25)

    def test_progress_status_mentions_elapsed_and_eta(self):
        from src.core.ffmpeg_runner import Progress

        text = format_progress_status(
            Progress(percent=25, line="", elapsed=5.0, total_sec=20.0)
        )
        self.assertIn("25%", text)
        self.assertIn("elapsed 0:05", text)
        self.assertIn("ETA 0:15", text)

    def test_temp_output_path_keeps_suffix(self):
        temp = temp_output_path(Path("/tmp/out.mp4"))
        self.assertEqual(temp.name, "out.part.mp4")


class TestRunFFmpeg(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.output = self.root / "out.mp4"

    def tearDown(self):
        self.temp.cleanup()

    def test_missing_binary_is_reported(self):
        result = run_ffmpeg(
            [str(self.root / "missing"), str(self.output)], self.output
        )
        self.assertFalse(result.ok)
        self.assertIn("not found", result.message)

    @POSIX_ONLY
    def test_success_moves_part_file_onto_target(self):
        binary = scripted_binary(
            self.root / "ffmpeg",
            "last=''\nfor arg in \"$@\"; do last=\"$arg\"; done\n"
            "echo rendered > \"$last\"",
        )
        result = run_ffmpeg([str(binary), str(self.output)], self.output)
        self.assertTrue(result.ok, result.message)
        self.assertEqual(self.output.read_text().strip(), "rendered")
        self.assertFalse(temp_output_path(self.output).exists())

    @POSIX_ONLY
    def test_failure_keeps_previous_file_and_removes_part(self):
        binary = scripted_binary(
            self.root / "ffmpeg",
            "last=''\nfor arg in \"$@\"; do last=\"$arg\"; done\n"
            "echo broken > \"$last\"\necho 'Error: broken' 1>&2\nexit 1",
        )
        self.output.write_bytes(b"previous")
        result = run_ffmpeg([str(binary), str(self.output)], self.output)
        self.assertFalse(result.ok)
        self.assertIn("broken", result.message)
        self.assertEqual(self.output.read_bytes(), b"previous")
        self.assertFalse(temp_output_path(self.output).exists())

    @POSIX_ONLY
    def test_cancel_stops_a_silent_ffmpeg(self):
        binary = scripted_binary(self.root / "ffmpeg", "sleep 30")
        result = run_ffmpeg(
            [str(binary), str(self.output)],
            self.output,
            should_cancel=lambda: True,
        )
        self.assertFalse(result.ok)
        self.assertIn("cancelled", result.message.lower())
        self.assertTrue(result.cancelled)
        self.assertFalse(self.output.exists())
        self.assertFalse(temp_output_path(self.output).exists())

    @POSIX_ONLY
    def test_stderr_tail_is_bounded(self):
        binary = scripted_binary(
            self.root / "ffmpeg",
            "i=0\nwhile [ $i -lt 500 ]; do echo \"line $i\" 1>&2; i=$((i+1)); done\n"
            "exit 1",
        )
        result = run_ffmpeg([str(binary), str(self.output)], self.output)
        self.assertFalse(result.ok)
        self.assertLessEqual(len(result.stderr_tail), 200)
        self.assertIn("line 499", result.message)

    @unittest.skipUnless(HAS_FFMPEG, "real ffmpeg not installed on PATH")
    def test_real_render_reports_progress(self):
        source = self.root / "source.mp4"
        subprocess.run(
            [
                FFMPEG, "-y", "-f", "lavfi",
                "-i", "testsrc=duration=1:size=64x64:rate=10",
                "-c:v", "libx264", "-preset", "ultrafast", str(source),
            ],
            capture_output=True,
            check=True,
        )
        seen = []
        result = run_ffmpeg(
            [
                FFMPEG, "-y", "-i", str(source), "-c:v", "libx264",
                "-preset", "ultrafast", str(self.output),
            ],
            self.output,
            total_sec=1.0,
            on_progress=seen.append,
        )
        self.assertTrue(result.ok, result.message)
        self.assertTrue(self.output.is_file())
        self.assertTrue(seen)
        self.assertGreater(result.elapsed, 0.0)


if __name__ == "__main__":
    unittest.main()
