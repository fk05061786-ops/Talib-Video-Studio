"""Export volume gain regression tests (QA item: 50% exported silent).

Gain mapping under test: export-panel slider is percent 0-200, settings
carry it as a linear factor 0.0-2.0 (slider/100), and the sequence
renderer applies it once per clip as ffmpeg ``volume=<linear>``.
A 50% export must therefore measure about -6.02 dB against the 100%
export, and 100% must match the input level (mono sources included:
the forced-stereo output must not shave 3 dB via swr upmix).
"""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.core.sequence_renderer import SequenceRenderer

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"


def run(*args: str) -> str:
    result = subprocess.run(list(args), capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise AssertionError((result.stderr or result.stdout)[-1200:])
    return result.stdout.strip()


def mean_volume(path: Path) -> float:
    result = subprocess.run(
        [FFMPEG, "-v", "info", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, check=False,
    )
    match = re.search(r"mean_volume:\s*(-?[0-9.]+) dB", result.stderr + result.stdout)
    if match is None:
        raise AssertionError("mean_volume not reported")
    return float(match.group(1))


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestExportVolumeGain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.tone = cls.root / "tone.mp4"
        run(
            FFMPEG, "-y", "-f", "lavfi",
            "-i", "color=c=white:s=160x120:r=10:d=1",
            "-f", "lavfi",
            "-i", "sine=frequency=440:sample_rate=44100:duration=1",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(cls.tone),
        )
        cls.renderer = SequenceRenderer(FFMPEG, FFPROBE)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def clip(self, clip_id: str = "v", track: int = 1, **extra) -> dict:
        data = {
            "id": clip_id,
            "name": "tone.mp4",
            "path": str(self.tone),
            "start": 0,
            "duration": 1000,
            "track_index": track,
            "in_point_ms": 0,
            "out_point_ms": 1000,
            "speed": 1.0,
        }
        data.update(extra)
        return data

    def render_mean(self, name: str, clips: list, **kwargs) -> float:
        output = self.root / f"{name}.mp4"
        ok, message = self.renderer.render(
            clips, output, fps=10, resolution="160x120", **kwargs
        )
        self.assertTrue(ok, message)
        return mean_volume(output)

    def test_100_percent_matches_input_and_50_percent_is_minus_6db(self):
        source = mean_volume(self.tone)
        full = self.render_mean(
            "vol100", [self.clip()], defaults={"volume": 1.0},
            track_types={1: "video"},
        )
        half = self.render_mean(
            "vol50", [self.clip()], defaults={"volume": 0.5},
            track_types={1: "video"},
        )
        self.assertAlmostEqual(full, source, delta=0.6)
        self.assertAlmostEqual(half - full, -6.02, delta=0.75)

    def test_clip_volume_overrides_global_default(self):
        full = self.render_mean(
            "vol100_ref", [self.clip()], defaults={"volume": 1.0},
            track_types={1: "video"},
        )
        half = self.render_mean(
            "vol50_clip",
            [self.clip(volume=0.5)],
            defaults={"volume": 1.0},
            track_types={1: "video"},
        )
        self.assertAlmostEqual(half - full, -6.02, delta=0.75)


if __name__ == "__main__":
    unittest.main()
