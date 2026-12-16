"""C1 tests: Set In/Set Out become a real timeline export range.

``apply_export_range`` slices SequenceClips to [range_in, range_out),
rebases them to zero and adjusts source in-points; the sequence
renderer honours the range so exports contain only that segment.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.core.sequence_renderer import (
    SequenceClip,
    SequenceRenderer,
    apply_export_range,
)

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"


def make_clip(**overrides):
    fields = dict(
        id="v1",
        path=Path("clip.mp4"),
        start_ms=0,
        duration_ms=10000,
        in_ms=0,
        out_ms=10000,
        track_index=1,
        track_type="video",
        speed=1.0,
        volume=1.0,
        opacity=1.0,
        pos_x=0,
        pos_y=0,
    )
    fields.update(overrides)
    return SequenceClip(**fields)


class TestApplyExportRange(unittest.TestCase):
    def test_absent_or_invalid_range_unchanged(self):
        clips = [make_clip()]
        self.assertEqual(apply_export_range(clips), clips)
        self.assertEqual(apply_export_range(clips, None, 5000), clips)
        self.assertEqual(apply_export_range(clips, 5000, 1000), clips)
        self.assertEqual(apply_export_range(clips, 3000, 3000), clips)

    def test_middle_slice_rebases_and_advances_in_point(self):
        (clip,) = apply_export_range([make_clip()], 2000, 5000)
        self.assertEqual(clip.start_ms, 0)
        self.assertEqual(clip.duration_ms, 3000)
        self.assertEqual(clip.in_ms, 2000)

    def test_tail_slice_keeps_start_offset(self):
        clips = [make_clip(start_ms=6000, in_ms=6000, out_ms=16000)]
        (clip,) = apply_export_range(clips, 3000, 9000)
        self.assertEqual(clip.start_ms, 3000)
        self.assertEqual(clip.duration_ms, 3000)
        self.assertEqual(clip.in_ms, 6000)

    def test_head_slice_with_speed_scales_in_point(self):
        (clip,) = apply_export_range([make_clip(speed=2.0)], 1000, 4000)
        self.assertEqual(clip.duration_ms, 3000)
        self.assertEqual(clip.in_ms, 2000)

    def test_outside_clips_dropped(self):
        clips = [
            make_clip(id="before", start_ms=0, duration_ms=1000,
                      in_ms=0, out_ms=1000),
            make_clip(id="inside", start_ms=2000, duration_ms=2000,
                      in_ms=0, out_ms=2000),
            make_clip(id="after", start_ms=9000, duration_ms=1000,
                      in_ms=0, out_ms=1000),
        ]
        result = apply_export_range(clips, 1500, 5000)
        self.assertEqual([clip.id for clip in result], ["inside"])
        self.assertEqual(result[0].start_ms, 500)

    def test_fades_and_xfade_dropped_at_cuts(self):
        clip = make_clip(
            fade_in_ms=500,
            fade_out_ms=500,
            audio_fade_in_ms=300,
            audio_fade_out_ms=300,
            xfade_to="v2",
            xfade_duration_ms=800,
        )
        (sliced,) = apply_export_range([clip], 2000, 8000)
        self.assertEqual(sliced.fade_in_ms, 0)
        self.assertEqual(sliced.fade_out_ms, 0)
        self.assertEqual(sliced.audio_fade_in_ms, 0)
        self.assertEqual(sliced.audio_fade_out_ms, 0)
        self.assertIsNone(sliced.xfade_to)
        self.assertEqual(sliced.xfade_duration_ms, 0)

    def test_full_cover_range_keeps_fades(self):
        clip = make_clip(fade_in_ms=500, fade_out_ms=500)
        (sliced,) = apply_export_range([clip], 0, 10000)
        self.assertEqual(sliced.fade_in_ms, 500)
        self.assertEqual(sliced.fade_out_ms, 500)


@unittest.skipUnless(HAS_FFMPEG, "FFmpeg/ffprobe not available")
class TestExportRangeRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        root = Path(cls._tmp.name)
        cls.source = root / "src.mp4"
        subprocess.run(
            [
                FFMPEG, "-y", "-f", "lavfi",
                "-i", "color=c=red:s=160x120:r=10:d=3",
                "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=3",
                "-c:v", "libx264", "-preset", "ultrafast",
                "-c:a", "aac", "-shortest", str(cls.source),
            ],
            capture_output=True, check=True,
        )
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
                "duration": 3000,
                "in_point_ms": 0,
                "out_point_ms": 3000,
                "track_index": 1,
                "speed": 1.0,
            }
        ]

    def _duration(self, path):
        out = subprocess.run(
            [FFPROBE, "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, check=True,
        )
        return float(out.stdout.strip())

    def test_render_range_only_segment(self):
        target = self.root / "ranged.mp4"
        ok, message = self.renderer.render(
            self._clips(), target, fps=10, resolution="160x120",
            range_in_ms=1000, range_out_ms=2000,
        )
        self.assertTrue(ok, message)
        self.assertAlmostEqual(self._duration(target), 1.0, delta=0.35)

    def test_render_without_range_full_clip(self):
        target = self.root / "full.mp4"
        ok, message = self.renderer.render(
            self._clips(), target, fps=10, resolution="160x120",
        )
        self.assertTrue(ok, message)
        self.assertAlmostEqual(self._duration(target), 3.0, delta=0.35)

    def test_range_outside_timeline_fails_clearly(self):
        target = self.root / "outside.mp4"
        ok, message = self.renderer.render(
            self._clips(), target, fps=10, resolution="160x120",
            range_in_ms=9000, range_out_ms=10000,
        )
        self.assertFalse(ok)
        self.assertIn("Export range", message)


if __name__ == "__main__":
    unittest.main()
