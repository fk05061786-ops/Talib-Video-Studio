"""Tests for FFmpegExporter.build_concat_command (legacy concat path).

The method now delegates to the active sequence pipeline
(``normalize_clips`` + ``build_sequence_command``); these tests pin
the legacy playlist-style input mapping (``start_sec`` /
``duration_sec`` / positional ``transitions`` / ``muted_tracks``).
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.utils.ffmpeg import FFmpegExporter


class TestBuildConcatCommand(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.exporter = FFmpegExporter("ffmpeg")

    def _touch(self, name):
        path = self.dir / name
        path.touch()
        return path

    def _clip(self, path, **kwargs):
        clip = {"path": path, "track_index": kwargs.pop("track_index", 0)}
        clip.update(kwargs)
        return clip

    def test_trim_mapping_and_muted_skip(self):
        a = self._touch("a.mp4")
        b = self._touch("b.mp4")
        cmd = self.exporter.build_concat_command(
            [
                self._clip(a, start_sec=1.5, duration_sec=2.0),
                self._clip(b, track_index=1, duration_sec=1.0),
            ],
            self.dir / "out.mp4",
            muted_tracks=[1],
        )
        self.assertIn("-ss", cmd)
        self.assertIn("1.500", cmd)
        self.assertIn("-t", cmd)
        self.assertIn("2.000", cmd)
        self.assertIn(str(a), cmd)
        self.assertNotIn(str(b), cmd)
        self.assertEqual(cmd[-1], str(self.dir / "out.mp4"))

    def test_all_muted_raises(self):
        a = self._touch("a.mp4")
        with self.assertRaises(ValueError):
            self.exporter.build_concat_command(
                [self._clip(a, duration_sec=1.0)],
                self.dir / "out.mp4",
                muted_tracks=[0],
            )

    def test_missing_file_skipped_then_raises(self):
        a = self._touch("a.mp4")
        missing = self.dir / "nope.mp4"
        cmd = self.exporter.build_concat_command(
            [
                self._clip(missing, duration_sec=1.0),
                self._clip(a, duration_sec=1.0),
            ],
            self.dir / "out.mp4",
        )
        self.assertIn(str(a), cmd)
        self.assertNotIn(str(missing), cmd)
        with self.assertRaises(ValueError):
            self.exporter.build_concat_command(
                [self._clip(missing, duration_sec=1.0)],
                self.dir / "out.mp4",
            )

    def test_transition_uses_xfade(self):
        a = self._touch("a.mp4")
        b = self._touch("b.mp4")
        cmd = self.exporter.build_concat_command(
            [
                self._clip(a, duration_sec=2.0),
                self._clip(b, duration_sec=2.0),
            ],
            self.dir / "out.mp4",
            transitions=[{"duration_ms": 500, "kind": "crossfade"}],
        )
        self.assertIn("xfade=", " ".join(cmd))

    def test_sequential_without_transition(self):
        a = self._touch("a.mp4")
        b = self._touch("b.mp4")
        cmd = self.exporter.build_concat_command(
            [
                self._clip(a, duration_sec=2.0),
                self._clip(b, duration_sec=2.0),
            ],
            self.dir / "out.mp4",
        )
        joined = " ".join(cmd)
        self.assertIn("overlay=", joined)
        self.assertNotIn("xfade=", joined)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not on PATH")
    def test_duration_probed_when_missing(self):
        clip = self.dir / "real.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi",
                "-i", "color=c=red:s=160x120:d=0.5:r=10",
                str(clip),
            ],
            capture_output=True,
            check=True,
        )
        cmd = self.exporter.build_concat_command(
            [self._clip(clip)], self.dir / "out.mp4"
        )
        self.assertIn("-t", cmd)
        self.assertTrue(
            any(token.startswith("0.5") for token in cmd),
            f"expected probed ~0.5s duration in {cmd}",
        )


if __name__ == "__main__":
    unittest.main()
