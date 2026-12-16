"""Motion/Transform tests: scale, position X/Y and rotation.

Covers the shared transform filter stage used by both the sequence
renderer (export) and preview_command (Program Monitor): identity
values must reproduce the historical centred pad byte-for-byte, and
non-identity transforms must render identically in both paths.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.core import preview_command
from src.core.sequence_renderer import (
    _clip_video_filters,
    _transform_filters,
    normalize_clips,
)

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def _clip_dict(path, **extra):
    data = {
        "id": "c1",
        "path": str(path),
        "start": 0,
        "duration": 1000,
        "in_point_ms": 0,
        "out_point_ms": 1000,
        "track_index": 1,
        "speed": 1.0,
    }
    data.update(extra)
    return data


class TestTransformFilterStrings(unittest.TestCase):
    def test_identity_matches_historical_pad(self):
        self.assertEqual(
            _transform_filters(64, 64, 1.0, 0, 0, 0.0),
            ["pad=64:64:(ow-iw)/2:(oh-ih)/2"],
        )

    def test_preview_helper_mirrors_renderer(self):
        cases = [
            (64, 64, 1.0, 0, 0, 0.0),
            (64, 64, 2.0, 0, 0, 0.0),
            (64, 64, 0.5, 12, -8, 30.0),
            (1920, 1080, 1.25, -100, 40, -45.0),
            (320, 240, 1.0, 0, 10, 0.0),
        ]
        for args in cases:
            with self.subTest(args=args):
                self.assertEqual(
                    _transform_filters(*args),
                    preview_command._transform_filters(*args),
                )

    def test_scale_filter_emitted(self):
        joined = ",".join(_transform_filters(64, 64, 2.0, 0, 0, 0.0))
        self.assertIn("scale=iw*2.000000:ih*2.000000", joined)
        self.assertIn("crop=", joined)

    def test_rotation_filter_emitted(self):
        joined = ",".join(_transform_filters(64, 64, 1.0, 0, 0, 90.0))
        self.assertIn("rotate=1.570796:", joined)
        self.assertIn("ow=iw*abs(cos(1.570796))+ih*abs(sin(1.570796))", joined)
        self.assertIn("oh=iw*abs(sin(1.570796))+ih*abs(cos(1.570796))", joined)

    def test_position_offsets_in_expressions(self):
        joined = ",".join(_transform_filters(64, 64, 1.0, 40, -15, 0.0))
        self.assertIn("/2+40", joined)
        self.assertIn("/2-15", joined)


@unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg/ffprobe not on PATH")
class TestTransformNormalizeAndRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.src = Path(cls._tmp.name) / "red64x32.mp4"
        subprocess.run(
            [
                FFMPEG, "-y", "-v", "error",
                "-f", "lavfi", "-i", "color=c=red:s=64x32:d=1:r=30",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(cls.src),
            ],
            check=True,
            capture_output=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _normalized(self, **extra):
        usable, warnings = normalize_clips(
            [_clip_dict(self.src, **extra)],
            track_types={1: "video"},
            ffprobe_bin=FFPROBE,
        )
        self.assertEqual(warnings, [])
        self.assertEqual(len(usable), 1)
        return usable[0]

    def test_normalize_parses_transform_with_clamps(self):
        clip = self._normalized(scale=1.5, pos_x=12, pos_y=-6, rotation=30.0)
        self.assertEqual(clip.scale, 1.5)
        self.assertEqual((clip.pos_x, clip.pos_y), (12, -6))
        self.assertEqual(clip.rotation, 30.0)

        wild = self._normalized(scale=9.0, rotation=-720.0)
        self.assertEqual(wild.scale, 4.0)
        self.assertEqual(wild.rotation, -360.0)

        plain = self._normalized()
        self.assertEqual((plain.scale, plain.rotation), (1.0, 0.0))

    def _frame(self, clip, width=64, height=64):
        filters = ",".join(_clip_video_filters(clip, width, height))
        result = subprocess.run(
            [
                FFMPEG, "-y", "-v", "error", "-i", str(self.src),
                "-vf", filters, "-frames:v", "1",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
            ],
            capture_output=True,
            check=True,
        )
        data = result.stdout
        self.assertEqual(len(data), width * height * 3)
        return data

    def _pixel(self, data, x, y, width=64):
        idx = (y * width + x) * 3
        return data[idx], data[idx + 1], data[idx + 2]

    def _assert_red(self, data, x, y):
        r, g, _b = self._pixel(data, x, y)
        self.assertGreater(r, 150, f"expected red at {(x, y)}, got {(r, g)}")
        self.assertLess(g, 80, f"expected red at {(x, y)}, got {(r, g)}")

    def _assert_black(self, data, x, y):
        r, g, _b = self._pixel(data, x, y)
        self.assertLess(r, 60, f"expected black at {(x, y)}, got {(r, g)}")

    def test_render_identity_letterboxes(self):
        frame = self._frame(self._normalized())
        self._assert_red(frame, 32, 32)
        self._assert_black(frame, 32, 2)

    def test_render_scale_down(self):
        frame = self._frame(self._normalized(scale=0.5))
        self._assert_red(frame, 32, 32)
        self._assert_black(frame, 32, 2)
        self._assert_black(frame, 2, 32)

    def test_render_scale_up_fills_frame(self):
        frame = self._frame(self._normalized(scale=2.0))
        self._assert_red(frame, 2, 2)
        self._assert_red(frame, 32, 32)

    def test_render_rotation_90(self):
        frame = self._frame(self._normalized(rotation=90.0))
        self._assert_red(frame, 32, 32)
        self._assert_black(frame, 4, 32)

    def test_render_position_y_offset(self):
        frame = self._frame(self._normalized(pos_y=10))
        self._assert_red(frame, 32, 30)
        self._assert_black(frame, 32, 20)


if __name__ == "__main__":
    unittest.main()
