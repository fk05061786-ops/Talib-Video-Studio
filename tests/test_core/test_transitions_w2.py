"""Phase W2 core tests: cinematic xfade/acrossfade transitions."""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.core.preview_command import build_composed_preview_command
from src.core.project_file import ProjectDocument, load_project, save_project
from src.core.sequence_renderer import (
    SequenceRenderer,
    build_acrossfade_filter,
    build_xfade_filter,
    normalize_clips,
)
from src.core.transitions import (
    TRANSITION_PRESETS,
    make_transition,
    safe_xfade_duration_ms,
    transition_fade_map,
    transition_short_label,
    video_transition_fade_map,
    xfade_type_for,
)
from src.core.undo import TimelineState

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"


def run(*args: str) -> str:
    result = subprocess.run(
        list(args), capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise AssertionError((result.stderr or result.stdout)[-1200:])
    return result.stdout.strip()


def make_tone_clip(path: Path, color: str, freq: int) -> Path:
    run(
        FFMPEG, "-y", "-f", "lavfi",
        "-i", f"color=c={color}:s=64x48:r=10:d=2.0",
        "-f", "lavfi",
        "-i", f"sine=frequency={freq}:sample_rate=44100:duration=2.0",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(path),
    )
    return path


def clip(cid: str, path: Path, start: int, duration: int, track: int = 0) -> dict:
    return {
        "id": cid,
        "name": Path(str(path)).name,
        "path": str(path),
        "start": start,
        "duration": duration,
        "track_index": track,
        "in_point_ms": 0,
        "out_point_ms": duration,
        "speed": 1.0,
    }


def transition(kind: str, duration: int, frm: str = "a", to: str = "b") -> dict:
    return {
        "kind": kind,
        "duration_ms": duration,
        "from_id": frm,
        "to_id": to,
        "track_index": 0,
    }


def duration_of(path: Path) -> float:
    text = run(
        FFPROBE, "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path),
    )
    return float(text)


def frame_bytes(path: Path, seconds: float) -> bytes:
    result = subprocess.run(
        [
            FFMPEG, "-v", "error", "-ss", f"{seconds:.3f}", "-i", str(path),
            "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        capture_output=True,
        check=False,
    )
    if len(result.stdout) < 3:
        raise AssertionError("no frame decoded")
    return result.stdout


def mean_volume(path: Path, seconds: float, length: float = 0.3) -> float:
    result = subprocess.run(
        [
            FFMPEG, "-v", "info", "-ss", f"{seconds:.3f}", "-t", f"{length:.3f}",
            "-i", str(path), "-af", "volumedetect", "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    match = re.search(r"mean_volume:\s*(-?[0-9.]+) dB", result.stderr + result.stdout)
    if match is None:
        raise AssertionError("mean_volume not reported")
    return float(match.group(1))


class TestTransitionVocabulary(unittest.TestCase):
    def test_xfade_type_for_all_kinds(self):
        self.assertEqual(xfade_type_for("crossfade"), "fade")
        self.assertEqual(xfade_type_for("dissolve"), "dissolve")
        for name in (
            "fade", "fadeblack", "fadewhite", "wipeleft", "wiperight",
            "slideleft", "slideright", "smoothleft", "circleopen",
        ):
            self.assertEqual(xfade_type_for(name), name)

    def test_xfade_type_for_invalid(self):
        for bad in ("wipe", "", None, "zoom", "none"):
            self.assertIsNone(xfade_type_for(bad))

    def test_presets_labels(self):
        labels = [label for label, _ in TRANSITION_PRESETS]
        self.assertEqual(
            labels,
            [
                "None", "Cross Dissolve", "Dip to Black", "Dip to White",
                "Wipe Left", "Wipe Right", "Slide Left", "Slide Right",
                "Smooth Left", "Circle Open",
            ],
        )
        self.assertEqual(TRANSITION_PRESETS[0], ("None", None))

    def test_short_labels(self):
        self.assertEqual(transition_short_label("wipeleft"), "WL")
        self.assertEqual(transition_short_label("fadeblack"), "DB")
        self.assertEqual(transition_short_label("circleopen"), "CO")
        self.assertEqual(transition_short_label("crossfade"), "XD")
        self.assertEqual(transition_short_label("bogus"), "TR")

    def test_safe_duration_table(self):
        # Requested larger than overlap -> overlap wins.
        self.assertEqual(safe_xfade_duration_ms(900, 400, 1000, 1000), 400)
        # Requested == min duration -> strictly below min.
        self.assertEqual(safe_xfade_duration_ms(400, 400, 400, 2000), 399)
        # No overlap / no request -> 0.
        self.assertEqual(safe_xfade_duration_ms(500, 0, 2000, 2000), 0)
        self.assertEqual(safe_xfade_duration_ms(0, 500, 2000, 2000), 0)
        # Normal case passes through.
        self.assertEqual(safe_xfade_duration_ms(500, 800, 2000, 2000), 500)

    def test_filter_builders(self):
        self.assertEqual(
            build_xfade_filter("wipeleft", 500, 1500),
            "xfade=transition=wipeleft:duration=0.500:offset=1.500",
        )
        self.assertEqual(
            build_xfade_filter("crossfade", 400, 600),
            "xfade=transition=fade:duration=0.400:offset=0.600",
        )
        self.assertEqual(
            build_xfade_filter("fadeblack", 250, 0),
            "xfade=transition=fadeblack:duration=0.250:offset=0.000",
        )
        self.assertEqual(
            build_xfade_filter("circleopen", 3000, 1000),
            "xfade=transition=circleopen:duration=3.000:offset=1.000",
        )
        self.assertEqual(build_acrossfade_filter(400), "acrossfade=d=0.400")

    def test_fade_maps_split(self):
        wipe = [transition("wipeleft", 500)]
        audio_map = transition_fade_map(wipe)
        video_map = video_transition_fade_map(wipe)
        # Audio fades cover every kind; video fades only blend-like kinds.
        self.assertEqual(audio_map["a"], (0, 500))
        self.assertEqual(audio_map["b"], (500, 0))
        self.assertNotIn("a", video_map)
        cross = [transition("crossfade", 400)]
        self.assertEqual(transition_fade_map(cross)["b"], (400, 0))
        self.assertEqual(video_transition_fade_map(cross)["b"], (400, 0))

    def test_make_transition_new_kinds(self):
        first = {"id": "a", "start": 0, "duration": 2000, "track_index": 0}
        second = {"id": "b", "start": 1500, "duration": 2000, "track_index": 0}
        made = make_transition(first, second, 500, "wipeleft")
        self.assertIsNotNone(made)
        self.assertEqual(made.kind, "wipeleft")
        self.assertEqual(made.duration_ms, 500)
        self.assertIsNone(make_transition(first, second, 500, "wipe"))


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestW2CommandsAndRenders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.red = make_tone_clip(cls.root / "red.mp4", "red", 440)
        cls.blue = make_tone_clip(cls.root / "blue.mp4", "blue", 880)
        cls.renderer = SequenceRenderer(FFMPEG, FFPROBE)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def prepare_argv(self, clips, transitions=None, track_types=None):
        command, _duration, warnings = self.renderer.prepare(
            clips,
            self.root / "out.mp4",
            fps=10,
            resolution="64x48",
            transitions=transitions,
            track_types=track_types,
        )
        self.assertIsNotNone(command, " ".join(warnings))
        return " ".join(command)

    def test_identity_no_transition_filters(self):
        argv = self.prepare_argv([
            clip("a", self.red, 0, 1000),
            clip("b", self.blue, 1000, 1000),
        ])
        self.assertNotIn("xfade=", argv)
        self.assertNotIn("acrossfade", argv)

    def test_crossfade_maps_to_fade_with_clamp_and_acrossfade(self):
        argv = self.prepare_argv(
            [clip("a", self.red, 0, 1000), clip("b", self.blue, 600, 1000)],
            transitions=[transition("crossfade", 900)],
        )
        # 900 requested, 400 overlap -> clamped to 400.
        self.assertIn("xfade=transition=fade:duration=0.400", argv)
        self.assertIn("acrossfade=d=0.400", argv)

    def test_fadeblack_and_wipeleft_types(self):
        clips = [clip("a", self.red, 0, 1000), clip("b", self.blue, 600, 1000)]
        argv = self.prepare_argv(clips, transitions=[transition("fadeblack", 400)])
        self.assertIn("xfade=transition=fadeblack:duration=0.400", argv)
        argv = self.prepare_argv(clips, transitions=[transition("wipeleft", 400)])
        self.assertIn("xfade=transition=wipeleft:duration=0.400", argv)
        self.assertIn("acrossfade=d=0.400", argv)

    def test_acrossfade_skipped_with_extra_audio_track(self):
        clips = [
            clip("a", self.red, 0, 1000),
            clip("b", self.blue, 600, 1000),
            clip("music", self.blue, 0, 1600, track=1),
        ]
        argv = self.prepare_argv(
            clips,
            transitions=[transition("fade", 400)],
            track_types={0: "video", 1: "audio"},
        )
        self.assertIn("xfade=transition=fade:duration=0.400", argv)
        self.assertNotIn("acrossfade", argv)
        self.assertIn("amix=inputs=", argv)

    def test_partial_chain_falls_back_to_overlay(self):
        clips = [
            clip("a", self.red, 0, 1000),
            clip("b", self.blue, 600, 1000),
            clip("c", self.red, 1600, 1000),
        ]
        argv = self.prepare_argv(
            clips, transitions=[transition("crossfade", 400)]
        )
        # Not every junction transitions -> no xfade chain (overlay path).
        self.assertNotIn("xfade=", argv)

    def test_normalize_clamps_below_min_duration(self):
        clips = [clip("a", self.red, 0, 400), clip("b", self.blue, 0, 2000)]
        usable, _warnings = normalize_clips(
            clips, transitions=[transition("wipeleft", 400)]
        )
        by_id = {c.id: c for c in usable}
        self.assertEqual(by_id["a"].xfade_type, "wipeleft")
        self.assertEqual(by_id["a"].xfade_duration_ms, 399)

    def test_preview_pair_uses_wipeleft_no_minterpolate(self):
        clips = [clip("a", self.red, 0, 2000), clip("b", self.blue, 1500, 2000)]
        state = TimelineState(
            clips=clips, transitions=[transition("wipeleft", 500)]
        )
        command = build_composed_preview_command(
            state, 0, 10, "64x48", "full", frame_limit=1
        )
        argv = " ".join(command.argv)
        self.assertIn("xfade=transition=wipeleft", argv)
        self.assertNotIn("minterpolate", argv)

    def test_preview_overlay_wipe_has_no_alpha_fade(self):
        clips = [clip("a", self.red, 0, 2000), clip("b", self.blue, 1500, 2000)]
        state = TimelineState(
            clips=clips, transitions=[transition("wipeleft", 500)]
        )
        # Frame 17 (1.7s) is past the pair-window start: overlay fallback,
        # and wipe must NOT get an alpha fade approximation.
        command = build_composed_preview_command(
            state, 17, 10, "64x48", "full", frame_limit=1
        )
        argv = " ".join(command.argv)
        self.assertNotIn("xfade=", argv)
        self.assertNotIn("fade=t=", argv)

    def test_preview_overlay_crossfade_still_fades(self):
        clips = [clip("a", self.red, 0, 2000), clip("b", self.blue, 1500, 2000)]
        state = TimelineState(
            clips=clips, transitions=[transition("crossfade", 500)]
        )
        command = build_composed_preview_command(
            state, 17, 10, "64x48", "full", frame_limit=1
        )
        argv = " ".join(command.argv)
        self.assertNotIn("xfade=", argv)
        self.assertIn("fade=t=", argv)

    def _render_pair(self, name, kind):
        clips = [clip("a", self.red, 0, 2000), clip("b", self.blue, 1500, 2000)]
        output = self.root / f"{name}.mp4"
        ok, message = self.renderer.render(
            clips,
            output,
            fps=10,
            resolution="64x48",
            transitions=[transition(kind, 500)],
        )
        self.assertTrue(ok, message)
        return output

    def test_real_fade_render_blends_and_keeps_audio(self):
        output = self._render_pair("fade_out", "fade")
        self.assertAlmostEqual(duration_of(output), 3.5, delta=0.35)
        mid = frame_bytes(output, 1.75)[:3]
        self.assertTrue(mid[0] > 20 and mid[2] > 20, tuple(mid))
        self.assertGreater(mean_volume(output, 0.5), -60)
        self.assertGreater(mean_volume(output, 3.1), -60)

    def test_real_wipeleft_render_blends_and_keeps_audio(self):
        output = self._render_pair("wipe_out", "wipeleft")
        self.assertAlmostEqual(duration_of(output), 3.5, delta=0.35)
        frame = frame_bytes(output, 1.75)
        pixels = [tuple(frame[i:i + 3]) for i in range(0, len(frame) - 2, 3)]
        self.assertTrue(any(p[0] > 150 for p in pixels), "red side missing")
        self.assertTrue(any(p[2] > 150 for p in pixels), "blue side missing")
        self.assertGreater(mean_volume(output, 0.5), -60)
        self.assertGreater(mean_volume(output, 3.1), -60)


class TestTvsPersistenceW2(unittest.TestCase):
    def _roundtrip(self, kind):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "proj.tvs"
            clips = [clip("a", Path("a.mp4"), 0, 2000), clip("b", Path("b.mp4"), 1500, 2000)]
            state = TimelineState(
                clips=clips, transitions=[transition(kind, 700)]
            )
            ok, message = save_project(path, ProjectDocument(timeline=state))
            self.assertTrue(ok, message)
            loaded, message = load_project(path)
            self.assertIsNotNone(loaded, message)
            self.assertEqual(len(loaded.timeline.transitions), 1)
            saved = loaded.timeline.transitions[0]
            self.assertEqual(saved["kind"], kind)
            self.assertEqual(saved["duration_ms"], 700)
            self.assertEqual(saved["from_id"], "a")
            self.assertEqual(saved["to_id"], "b")

    def test_new_kind_roundtrip(self):
        self._roundtrip("wipeleft")

    def test_legacy_kind_roundtrip(self):
        self._roundtrip("crossfade")


if __name__ == "__main__":
    unittest.main()
