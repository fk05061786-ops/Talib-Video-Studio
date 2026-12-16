"""Phase W1: clip speed / smooth slow-motion core tests.

atempo chaining, SequenceClip parsing, export-vs-preview filter
identity, real FFmpeg duration renders, and .tvs persistence.
"""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.core.preview_command import (
    build_composed_preview_command,
    build_preview_command,
)
from src.core.preview_timeline import ClipMapping, timeline_revision
from src.core.project_file import ProjectDocument, load_project, save_project
from src.core.sequence_renderer import (
    SequenceRenderer,
    _atempo_filters,
    atempo_filters,
    build_atempo_chain,
    build_sequence_command,
    normalize_clips,
)
from src.core.undo import TimelineState

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"


def run(*args):
    result = subprocess.run(list(args), capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise AssertionError((result.stderr or result.stdout)[-1200:])
    return result.stdout.strip()


def make_tone_clip(path: Path, duration: float = 2.0) -> Path:
    run(
        FFMPEG, "-y",
        "-f", "lavfi", "-i", f"testsrc2=size=64x48:rate=10:duration={duration}",
        "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:duration={duration}",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(path),
    )
    return path


def clip_dict(path, speed=1.0, smooth=None, duration=None, **extra):
    span = 2000
    data = {
        "id": "w1",
        "name": Path(str(path)).name,
        "path": str(path),
        "start": 0,
        "duration": int(duration if duration is not None else span / speed),
        "track_index": 0,
        "in_point_ms": 0,
        "out_point_ms": span,
        "speed": speed,
        "fps": 10,
    }
    if smooth is not None:
        data["smooth_slowmo"] = smooth
    data.update(extra)
    return data


def duration_of(path: Path) -> float:
    return float(run(
        FFPROBE, "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path),
    ))


def mean_volume(path: Path) -> float:
    result = subprocess.run(
        [FFMPEG, "-v", "info", "-i", str(path), "-af", "volumedetect",
         "-f", "null", "-"],
        capture_output=True, text=True, check=False,
    )
    match = re.search(r"mean_volume:\s*(-?[0-9.]+) dB", result.stderr + result.stdout)
    if match is None:
        raise AssertionError("mean_volume not reported")
    return float(match.group(1))


def chain_for(data):
    usable, warnings = normalize_clips([data])
    assert usable, warnings
    command, _dur = build_sequence_command(
        usable, "out.mp4", fps=10, resolution="64x48",
        audio_clips={usable[0].id: True},
    )
    return usable[0], " ".join(command)


class TestAtempoChaining(unittest.TestCase):
    def test_exact_shortcuts(self):
        self.assertEqual(_atempo_filters(0.25), ["atempo=0.5", "atempo=0.500000"])
        self.assertEqual(_atempo_filters(0.5), ["atempo=0.500000"])
        self.assertEqual(_atempo_filters(1.0), [])
        self.assertEqual(_atempo_filters(2.0), ["atempo=2.000000"])
        self.assertEqual(_atempo_filters(4.0), ["atempo=2.0", "atempo=2.000000"])

    def test_aliases_match(self):
        for speed in (0.25, 0.5, 1.0, 2.0, 4.0):
            self.assertEqual(atempo_filters(speed), _atempo_filters(speed))
            self.assertEqual(build_atempo_chain(speed), _atempo_filters(speed))

    def test_product_and_stage_bounds(self):
        for speed in (0.25, 0.3, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0):
            stages = _atempo_filters(speed)
            product = 1.0
            for stage in stages:
                value = float(stage.split("=", 1)[1])
                self.assertGreaterEqual(value, 0.5)
                self.assertLessEqual(value, 2.0)
                product *= value
            self.assertAlmostEqual(product, speed, places=5)

    def test_invalid_speeds_empty(self):
        self.assertEqual(_atempo_filters(0), [])
        self.assertEqual(_atempo_filters(-1.0), [])
        self.assertEqual(_atempo_filters(float("nan")), [])


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestNormalizeAndCommands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.src = make_tone_clip(Path(cls._tmp.name) / "src.mp4")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_smooth_parsing_and_defaults(self):
        cases = [
            (True, True), (False, False), ("true", True), ("false", False),
            (1, True), (0, False), (None, False),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                data = clip_dict(self.src, speed=0.5, smooth=raw)
                if raw is None:
                    data.pop("smooth_slowmo", None)
                usable, _ = normalize_clips([data])
                self.assertEqual(usable[0].smooth_slowmo, expected)

    def test_smooth_from_defaults(self):
        data = clip_dict(self.src, speed=0.5)
        usable, _ = normalize_clips([data], defaults={"smooth_slowmo": True})
        self.assertTrue(usable[0].smooth_slowmo)

    def test_identity_speed_one_no_extra_filters(self):
        for smooth in (False, True):
            with self.subTest(smooth=smooth):
                _clip, chain = chain_for(clip_dict(self.src, 1.0, smooth))
                self.assertNotIn("atempo=", chain)
                self.assertNotIn("minterpolate", chain)
                self.assertIn("/1.000000", chain)

    def test_slow_without_smooth_no_minterp(self):
        _clip, chain = chain_for(clip_dict(self.src, 0.5, False))
        self.assertIn("setpts=(PTS-STARTPTS)/0.500000", chain)
        self.assertIn("atempo=0.500000", chain)
        self.assertNotIn("minterpolate", chain)

    def test_slow_with_smooth_minterp_export_only(self):
        _clip, chain = chain_for(clip_dict(self.src, 0.5, True))
        self.assertIn("minterpolate=fps=10:", chain)
        self.assertIn("mi_mode=mci", chain)
        self.assertIn("atempo=0.500000", chain)

    def test_fast_with_smooth_no_minterp(self):
        _clip, chain = chain_for(clip_dict(self.src, 2.0, True))
        self.assertIn("/2.000000", chain)
        self.assertIn("atempo=2.000000", chain)
        self.assertNotIn("minterpolate", chain)

    def test_preview_never_minterpolates(self):
        mapping = ClipMapping(
            id="w1", path=str(self.src), track_index=0, track_type="video",
            start_ms=0, duration_ms=4000, in_point_ms=0, out_point_ms=2000,
            speed=0.5, source_ms=0, source_frame=0, timeline_ms=0,
            volume=1.0, opacity=1.0, hidden=False, smooth_slowmo=True,
        )
        argv = " ".join(build_preview_command(mapping, 10, "64x48").argv)
        self.assertIn("/0.500000", argv)
        self.assertNotIn("minterpolate", argv)

        state = TimelineState(clips=[clip_dict(self.src, 0.5, True)])
        composed = " ".join(
            build_composed_preview_command(state, 0, 10, "64x48").argv
        )
        self.assertNotIn("minterpolate", composed)

    def test_preview_revision_tracks_smooth(self):
        plain = TimelineState(clips=[clip_dict(self.src, 0.5, False)])
        smooth = TimelineState(clips=[clip_dict(self.src, 0.5, True)])
        self.assertNotEqual(timeline_revision(plain), timeline_revision(smooth))


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestRealRenders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.src = make_tone_clip(Path(cls._tmp.name) / "src.mp4")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _render(self, name, speed, smooth):
        out = Path(self._tmp.name) / name
        ok, message = SequenceRenderer().render(
            [clip_dict(self.src, speed, smooth)], out,
            fps=10, resolution="64x48",
        )
        self.assertTrue(ok, message)
        return out

    def test_half_speed_exports_double_duration_with_audio(self):
        out = self._render("half.mp4", 0.5, False)
        self.assertAlmostEqual(duration_of(out), 4.0, delta=0.35)
        self.assertGreater(mean_volume(out), -60.0)

    def test_double_speed_exports_half_duration_with_audio(self):
        out = self._render("double.mp4", 2.0, False)
        self.assertAlmostEqual(duration_of(out), 1.0, delta=0.3)
        self.assertGreater(mean_volume(out), -60.0)

    def test_smooth_slowmo_real_render(self):
        out = self._render("smooth.mp4", 0.5, True)
        self.assertAlmostEqual(duration_of(out), 4.0, delta=0.35)
        self.assertGreater(mean_volume(out), -60.0)


class TestPersistence(unittest.TestCase):
    def test_tvs_roundtrip_speed_and_smooth(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "proj.tvs"
            document = ProjectDocument(
                timeline=TimelineState(clips=[
                    {
                        "id": "w1", "path": "C:/scratch/src.mp4",
                        "start": 0, "duration": 4000, "track_index": 0,
                        "in_point_ms": 0, "out_point_ms": 2000,
                        "speed": 0.5, "smooth_slowmo": True,
                    }
                ])
            )
            ok, message = save_project(target, document)
            self.assertTrue(ok, message)
            loaded, message = load_project(target)
            self.assertIsNotNone(loaded, message)
            clip = loaded.timeline.clips[0]
            self.assertEqual(clip["speed"], 0.5)
            self.assertIs(clip["smooth_slowmo"], True)

    def test_old_clip_without_keys_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "old.tvs"
            document = ProjectDocument(
                timeline=TimelineState(clips=[
                    {
                        "id": "old", "path": "C:/scratch/old.mp4",
                        "start": 0, "duration": 2000, "track_index": 0,
                        "in_point_ms": 0, "out_point_ms": 2000,
                    }
                ])
            )
            ok, message = save_project(target, document)
            self.assertTrue(ok, message)
            loaded, message = load_project(target)
            self.assertIsNotNone(loaded, message)
            self.assertEqual(loaded.timeline.clips[0]["id"], "old")


if __name__ == "__main__":
    unittest.main()
