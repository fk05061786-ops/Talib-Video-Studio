"""C3 tests: .cube LUT import/applied via ffmpeg ``lut3d``.

``build_lut_filter`` escapes Windows paths for lut3d's two-level
filter parsing (drive colon must arrive as ``\\\\:``); a real render
with an R<->B swap LUT must turn a red clip blue, in export.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.core.grading import build_lut_filter, is_valid_cube_lut
from src.core.sequence_renderer import SequenceRenderer

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"

# Entries are ordered R-fastest; each output triple is (B, G, R) of
# its input, so red (1,0,0) maps to blue (0,0,1) and vice versa.
SWAP_LUT = """TITLE swap_rb
LUT_3D_SIZE 2
DOMAIN_MIN 0.0 0.0 0.0
DOMAIN_MAX 1.0 1.0 1.0
0.0 0.0 0.0
0.0 0.0 1.0
0.0 1.0 0.0
0.0 1.0 1.0
1.0 0.0 0.0
1.0 0.0 1.0
1.0 1.0 0.0
1.0 1.0 1.0
"""


def _standard_swap_cube(path, size=16):
    """Write a standard-size 3D swap LUT (R<->B), R-fastest ordering."""
    lines = ['TITLE "standard swap"', f"LUT_3D_SIZE {size}",
             "DOMAIN_MIN 0.0 0.0 0.0", "DOMAIN_MAX 1.0 1.0 1.0"]
    denom = size - 1
    for b in range(size):
        for g in range(size):
            for r in range(size):
                lines.append(f"{b/denom:.6f} {g/denom:.6f} {r/denom:.6f}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


class TestLutFilterBuilding(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cube = Path(self._tmp.name) / "swap.cube"
        self.cube.write_text(SWAP_LUT, encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_filter_escapes_windows_drive_colon(self):
        result = build_lut_filter(str(self.cube))
        self.assertTrue(result.startswith("lut3d="))
        # Two-level parsing: the drive colon must be double-escaped.
        self.assertIn("\\\\:", result)
        self.assertNotIn("\\", result.replace("\\\\", ""))

    def test_missing_or_empty_path_yields_no_filter(self):
        self.assertEqual(build_lut_filter(None), "")
        self.assertEqual(build_lut_filter(""), "")
        self.assertEqual(build_lut_filter(str(self.cube) + ".missing"), "")

    def test_1d_cube_rejected(self):
        # FFmpeg lut3d rejects 1D cubes ("3D LUT is empty"), so the app
        # must not accept LUT_1D_SIZE files at import time.
        one_d = Path(self._tmp.name) / "gamma1d.cube"
        one_d.write_text(
            'TITLE gamma\nLUT_1D_SIZE 16\n' + "\n".join(
                f"{(i/15) ** 0.5:.6f} {(i/15) ** 0.5:.6f} {(i/15) ** 0.5:.6f}"
                for i in range(16)
            ) + "\n",
            encoding="utf-8",
        )
        self.assertFalse(is_valid_cube_lut(str(one_d)))

    def test_standard_size_cube_validates(self):
        cube = _standard_swap_cube(Path(self._tmp.name) / "std16.cube", 16)
        self.assertTrue(is_valid_cube_lut(str(cube)))

    def test_cube_validation(self):
        self.assertTrue(is_valid_cube_lut(str(self.cube)))
        bogus = Path(self._tmp.name) / "bogus.cube"
        bogus.write_text("not a lut\n", encoding="utf-8")
        self.assertFalse(is_valid_cube_lut(str(bogus)))
        self.assertFalse(is_valid_cube_lut(str(self.cube) + ".missing"))
        self.assertFalse(is_valid_cube_lut(None))


@unittest.skipUnless(HAS_FFMPEG, "FFmpeg/ffprobe not available")
class TestLutRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        root = Path(cls._tmp.name)
        cls.source = root / "red.mp4"
        subprocess.run(
            [
                FFMPEG, "-y", "-f", "lavfi",
                "-i", "color=c=red:s=160x120:r=10:d=1",
                "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=1",
                "-c:v", "libx264", "-preset", "ultrafast",
                "-c:a", "aac", "-shortest", str(cls.source),
            ],
            capture_output=True, check=True,
        )
        cls.cube = root / "swap.cube"
        cls.cube.write_text(SWAP_LUT, encoding="utf-8")
        cls.renderer = SequenceRenderer(FFMPEG, FFPROBE)
        cls.root = root

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _clips(self):
        return [
            {
                "id": "v1",
                "path": str(self.source),
                "start": 0,
                "duration": 1000,
                "in_point_ms": 0,
                "out_point_ms": 1000,
                "track_index": 1,
                "speed": 1.0,
            }
        ]

    def _frame_pixel(self, video):
        frame = self.root / "frame.png"
        subprocess.run(
            [FFMPEG, "-y", "-i", str(video), "-frames:v", "1", str(frame)],
            capture_output=True, check=True,
        )
        raw = subprocess.run(
            [FFMPEG, "-y", "-i", str(frame), "-f", "rawvideo",
             "-pix_fmt", "rgb24", "-"],
            capture_output=True, check=True,
        ).stdout
        # Centre pixel of the 160x120 frame.
        offset = (60 * 160 + 80) * 3
        return tuple(raw[offset:offset + 3])

    def test_render_with_lut_swaps_channels(self):
        target = self.root / "with_lut.mp4"
        ok, message = self.renderer.render(
            self._clips(), target, fps=10, resolution="160x120",
            defaults={"lut_path": str(self.cube)},
        )
        self.assertTrue(ok, message)
        red, green, blue = self._frame_pixel(target)
        self.assertGreater(blue, 150)
        self.assertLess(red, 80)

    def test_render_with_standard_16_lut_swaps_channels(self):
        cube = _standard_swap_cube(self.root / "std16.cube", 16)
        target = self.root / "with_std16.mp4"
        ok, message = self.renderer.render(
            self._clips(), target, fps=10, resolution="160x120",
            defaults={"lut_path": str(cube)},
        )
        self.assertTrue(ok, message)
        red, green, blue = self._frame_pixel(target)
        self.assertGreater(blue, 150)
        self.assertLess(red, 80)

    def test_render_without_lut_keeps_red(self):
        target = self.root / "plain.mp4"
        ok, message = self.renderer.render(
            self._clips(), target, fps=10, resolution="160x120",
        )
        self.assertTrue(ok, message)
        red, green, blue = self._frame_pixel(target)
        self.assertGreater(red, 150)
        self.assertLess(blue, 80)


if __name__ == "__main__":
    unittest.main()
