"""Automated timeline sequence rendering tests with generated sample media."""

import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

try:  # real Qt needs no stub
    import PySide6.QtCore  # noqa: F401

    _NEED_QT_STUB = False
except ImportError:
    _NEED_QT_STUB = True

if _NEED_QT_STUB and "PySide6.QtCore" not in sys.modules:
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

from src.core.sequence_renderer import (
    SequenceRenderer,
    build_sequence_command,
    normalize_clips,
)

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


def make_clip(
    path: Path,
    color: str = "red",
    duration: float = 1.0,
    audio: str = "silence",
    frequency: int = 440,
    rate: int = 10,
) -> Path:
    """Generate a small H.264/AAC sample clip."""
    command = [
        FFMPEG, "-y", "-f", "lavfi",
        "-i", f"color=c={color}:s=160x120:r={rate}:d={duration}",
    ]
    if audio == "silence":
        command += [
            "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=mono:d={duration}",
        ]
    elif audio == "tone":
        command += [
            "-f", "lavfi",
            "-i", f"sine=frequency={frequency}:sample_rate=44100:duration={duration}",
        ]
    command += [
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(path),
    ]
    run(*command)
    return path


def make_two_color_clip(path: Path) -> Path:
    """Generate a clip whose first half is red and second half is blue."""
    run(
        FFMPEG, "-y",
        "-f", "lavfi", "-i", "color=c=red:s=160x120:r=10:d=1",
        "-f", "lavfi", "-i", "color=c=blue:s=160x120:r=10:d=1",
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=2",
        "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
        "-map", "[v]", "-map", "2:a", "-c:v", "libx264",
        "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-shortest", str(path),
    )
    return path


def clip(
    clip_id: str,
    path: Path,
    start: int,
    duration: int,
    track: int = 0,
    in_ms: int = 0,
    out_ms: int = None,
    speed: float = 1.0,
    **extra,
) -> dict:
    data = {
        "id": clip_id,
        "name": Path(str(path)).name,
        "path": str(path),
        "start": start,
        "duration": duration,
        "track_index": track,
        "in_point_ms": in_ms,
        "out_point_ms": out_ms if out_ms is not None else duration,
        "speed": speed,
    }
    data.update(extra)
    return data


def duration_of(path: Path) -> float:
    text = run(
        FFPROBE, "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path),
    )
    return float(text)


def frame_color(path: Path, seconds: float) -> tuple[int, int, int]:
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
    return tuple(result.stdout[:3])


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
    text = result.stderr + result.stdout
    match = re.search(r"mean_volume:\s*(-?[0-9.]+) dB", text)
    if match is None:
        raise AssertionError("mean_volume not reported")
    return float(match.group(1))


def audio_duration_of(path: Path) -> float:
    text = run(
        FFPROBE, "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path),
    )
    return float(text)


def assert_color(actual, expected, tolerance=25):
    for channel, value in zip(actual, expected):
        assert abs(channel - value) <= tolerance, (actual, expected)


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestSequenceRendering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.red = make_clip(cls.root / "red.mp4", "red", 1.0)
        cls.green = make_clip(cls.root / "green.mp4", "green", 1.0)
        cls.blue = make_clip(cls.root / "blue.mp4", "blue", 1.0)
        cls.two_color = make_two_color_clip(cls.root / "two_color.mp4")
        cls.silent = make_clip(cls.root / "silent.mp4", "white", 1.0, "silence")
        cls.tone = make_clip(cls.root / "tone.mp4", "white", 1.0, "tone", 880)
        cls.renderer = SequenceRenderer(FFMPEG, FFPROBE)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def render(self, name: str, clips: list, **kwargs) -> tuple[Path, str]:
        output = self.root / f"{name}.mp4"
        ok, message = self.renderer.render(
            clips, output, fps=10, resolution="160x120", **kwargs
        )
        self.assertTrue(ok, message)
        return output, message

    def test_two_clips_joined(self):
        clips = [
            clip("a", self.red, 0, 1000),
            clip("b", self.green, 1000, 1000),
        ]
        output, _ = self.render("joined", clips)
        self.assertAlmostEqual(duration_of(output), 2.0, delta=0.15)
        assert_color(frame_color(output, 0.5), (255, 0, 0))
        assert_color(frame_color(output, 1.5), (0, 128, 0))

    def test_three_clips_in_timeline_order(self):
        clips = [
            clip("first", self.blue, 0, 1000),
            clip("second", self.green, 1000, 1000),
            clip("third", self.red, 2000, 1000),
        ]
        output, _ = self.render("order", clips)
        self.assertAlmostEqual(duration_of(output), 3.0, delta=0.15)
        assert_color(frame_color(output, 0.5), (0, 0, 255))
        assert_color(frame_color(output, 1.5), (0, 128, 0))
        assert_color(frame_color(output, 2.5), (255, 0, 0))

    def test_trimmed_clips_use_in_and_out_points(self):
        clips = [
            clip("trimmed", self.two_color, 0, 1000, in_ms=1000, out_ms=2000),
        ]
        output, _ = self.render("trimmed", clips)
        self.assertAlmostEqual(duration_of(output), 1.0, delta=0.15)
        assert_color(frame_color(output, 0.5), (0, 0, 255))

    def test_different_durations_positions_and_speed(self):
        clips = [
            clip("a", self.red, 0, 1000),
            clip("b", self.green, 2000, 1000),
            clip("c", self.blue, 3000, 1000, speed=2.0),
        ]
        output, _ = self.render("gaps_speed", clips)
        self.assertAlmostEqual(duration_of(output), 3.5, delta=0.15)
        assert_color(frame_color(output, 2.5), (0, 128, 0))
        assert_color(frame_color(output, 3.2), (0, 0, 255))

    def test_audio_sync_with_silent_and_tone_clips(self):
        clips = [
            clip("silent", self.silent, 0, 1000),
            clip("tone", self.tone, 1000, 1000),
        ]
        output, _ = self.render("audio", clips)
        quiet = mean_volume(output, 0.5)
        loud = mean_volume(output, 1.5)
        self.assertLess(quiet, loud - 20)
        self.assertGreater(loud, -40)

    def test_audio_after_leading_gap_is_not_silent(self):
        # Regression (REAL_TEST_REPORT bug 1): on FFmpeg 9.1 the old
        # graph (per-clip adelay -> amix) truncated audio at the first
        # clip's start delay (0.51 s of silence), so any timeline whose
        # first audio starts after 0 ms exported silent audio. Three
        # trimmed tone clips with gaps must all sound, the gaps must
        # stay quiet, and audio duration must match the video/total.
        tone_a = make_clip(self.root / "gap_tone_a.mp4", "white", 3.0, "tone", 440)
        tone_b = make_clip(self.root / "gap_tone_b.mp4", "white", 3.0, "tone", 880)
        tone_c = make_clip(self.root / "gap_tone_c.mp4", "white", 3.0, "tone", 1320)
        # Paired V+A shape (the real edit): each file sits on a video
        # track and an audio track, so only the audio-track lanes feed
        # the mix. This is the shape that truncated to 0.5 s on 9.1.
        clips = []
        for suffix, path, start in (
            ("a", tone_a, 500), ("b", tone_b, 3000), ("c", tone_c, 6000)
        ):
            clips.append(
                clip(f"v{suffix}", path, start, 2000, track=1,
                     in_ms=500, out_ms=2500)
            )
            clips.append(
                clip(f"a{suffix}", path, start, 2000, track=2,
                     in_ms=500, out_ms=2500)
            )
        output, _ = self.render(
            "audio_gaps", clips, track_types={1: "video", 2: "audio"}
        )
        self.assertAlmostEqual(audio_duration_of(output), 8.0, delta=0.25)
        self.assertAlmostEqual(duration_of(output), 8.0, delta=0.25)
        gap0 = mean_volume(output, 0.05, length=0.3)
        tone1 = mean_volume(output, 1.0, length=0.5)
        gap1 = mean_volume(output, 2.65, length=0.25)
        tone2 = mean_volume(output, 3.5, length=0.5)
        gap2 = mean_volume(output, 5.2, length=0.5)
        tone3 = mean_volume(output, 6.5, length=0.5)
        for tone in (tone1, tone2, tone3):
            self.assertGreater(tone, -40)
        for gap in (gap0, gap1, gap2):
            self.assertLess(gap, min(tone1, tone2, tone3) - 20)

    def test_multiple_video_tracks_overlay(self):
        # UI stacking: track 0 is the top video row (V2), so it must
        # composite ON TOP of track 1 (V1) regardless of clip order.
        clips = [
            clip("bottom", self.red, 0, 1000, track=1),
            clip("top", self.green, 0, 1000, track=0),
        ]
        output, _ = self.render("tracks", clips)
        assert_color(frame_color(output, 0.5), (0, 128, 0))

    def test_transition_crossfade(self):
        clips = [
            clip("a", self.red, 0, 1000),
            clip("b", self.blue, 600, 1000),
        ]
        transitions = [
            {
                "kind": "crossfade", "duration_ms": 400,
                "from_id": "a", "to_id": "b", "track_index": 0,
            }
        ]
        output, _ = self.render("transition", clips, transitions=transitions)
        self.assertAlmostEqual(duration_of(output), 1.6, delta=0.15)
        middle = frame_color(output, 0.8)
        self.assertTrue(middle[0] > 20 and middle[2] > 20, middle)

    def test_transition_crossfades_audio_without_level_bump(self):
        first = make_clip(self.root / "tone_a.mp4", "white", 1.0, "tone", 440)
        second = make_clip(self.root / "tone_b.mp4", "white", 1.0, "tone", 440)
        clips = [
            clip("a", first, 0, 1000),
            clip("b", second, 600, 1000),
        ]
        transitions = [
            {
                "kind": "crossfade", "duration_ms": 400,
                "from_id": "a", "to_id": "b", "track_index": 0,
            }
        ]
        output, _ = self.render("transition_audio", clips, transitions=transitions)
        alone = mean_volume(output, 0.2, length=0.2)
        overlap = mean_volume(output, 0.7, length=0.2)
        self.assertLess(abs(overlap - alone), 2.0, (alone, overlap))

    def test_xfade_path_applies_clip_opacity(self):
        clips = [
            clip("a", self.red, 0, 1000, opacity=0.5),
            clip("b", self.blue, 600, 1000),
        ]
        transitions = [
            {
                "kind": "crossfade", "duration_ms": 400,
                "from_id": "a", "to_id": "b", "track_index": 0,
            }
        ]
        output, _ = self.render("xfade_opacity", clips, transitions=transitions)
        dimmed = frame_color(output, 0.3)
        self.assertLess(dimmed[0], 200, dimmed)
        self.assertGreater(dimmed[0], 40, dimmed)

    def test_transition_longer_than_overlap_is_clamped(self):
        clips = [
            clip("a", self.red, 0, 1000),
            clip("b", self.blue, 600, 1000),
        ]
        transitions = [
            {
                "kind": "crossfade", "duration_ms": 900,
                "from_id": "a", "to_id": "b", "track_index": 0,
            }
        ]
        command, _, _ = self.renderer.prepare(
            clips, transitions=transitions, output=str(self.root / "clamp.mp4")
        )
        filters = command[command.index("-filter_complex") + 1]
        self.assertIn("xfade=transition=fade:duration=0.400", filters)

    def test_output_equal_to_input_clip_is_rejected(self):
        clips = [clip("a", self.red, 0, 1000)]
        ok, message = self.renderer.render(
            clips, self.red, fps=10, resolution="160x120"
        )
        self.assertFalse(ok)
        self.assertIn("must differ", message)

    def test_missing_media_is_skipped_with_warning(self):
        clips = [
            clip("missing", self.root / "does_not_exist.mp4", 0, 1000),
            clip("valid", self.red, 0, 1000),
        ]
        output, message = self.render("missing", clips)
        self.assertIn("not found", message)
        assert_color(frame_color(output, 0.5), (255, 0, 0))

    def test_all_invalid_media_fails_cleanly(self):
        clips = [clip("bad", self.root / "missing.mp4", 0, 1000)]
        output = self.root / "invalid.mp4"
        ok, message = self.renderer.render(clips, output, fps=10, resolution="160x120")
        self.assertFalse(ok)
        self.assertIn("not found", message)
        self.assertFalse(output.exists())

    def test_cancellation_stops_render(self):
        long_clip = make_clip(self.root / "long.mp4", "red", 12.0)
        clips = [clip("long", long_clip, 0, 12000)]
        output = self.root / "cancelled.mp4"
        seen = []

        def cancel():
            return bool(seen)

        ok, message = self.renderer.render(
            clips,
            output,
            fps=10,
            resolution="160x120",
            on_progress=lambda percent, status: seen.append(percent),
            should_cancel=cancel,
        )
        self.assertFalse(ok)
        self.assertIn("cancelled", message.lower())
        self.assertFalse(output.exists())

    def test_per_clip_text_effect(self):
        clips = [
            clip(
                "text", self.red, 0, 1000,
                text_style={"text": "HELLO", "position": "center", "size": 24},
            )
        ]
        command, duration = build_sequence_command(
            normalize_clips(clips)[0],
            self.root / "text.mp4",
            fps=10,
            resolution="160x120",
            ffmpeg_bin=FFMPEG,
        )
        self.assertIn("drawtext=text='HELLO'", " ".join(command))
        self.assertAlmostEqual(duration, 1.0, delta=0.01)

    def test_paired_video_audio_clips_do_not_double_audio(self):
        # Paired import (same file on V1 + A1): only the audio-track clip
        # contributes audio; the video clip's embedded audio is excluded
        # so the mix is not doubled.
        clips = [
            clip("v", self.tone, 0, 1000, track=1),
            clip("a", self.tone, 0, 1000, track=2),
        ]
        command, _duration, _warnings = self.renderer.prepare(
            clips, self.root / "paired.mp4", fps=10, resolution="160x120",
            track_types={1: "video", 2: "audio"},
        )
        joined = " ".join(command)
        self.assertIn("[1:a]", joined)
        self.assertNotIn("[0:a]", joined)

    def test_muted_audio_track_silences_paired_export(self):
        # Muting A1 must silence the export even though V1's file has
        # embedded audio (regression: muted.mp4 exported loud).
        clips = [
            clip("v", self.tone, 0, 1000, track=1),
            clip("a", self.tone, 0, 1000, track=2),
        ]
        command, _duration, warnings = self.renderer.prepare(
            clips, self.root / "paired_muted.mp4", fps=10,
            resolution="160x120", muted_tracks=(2,),
            track_types={1: "video", 2: "audio"},
        )
        joined = " ".join(command)
        self.assertNotIn("[0:a]", joined)
        self.assertIn("anullsrc", joined)
        self.assertTrue(any("muted" in warning for warning in warnings))

    def test_video_only_timeline_keeps_embedded_audio(self):
        clips = [clip("v", self.tone, 0, 1000, track=1)]
        command, _duration, _warnings = self.renderer.prepare(
            clips, self.root / "video_only.mp4", fps=10,
            resolution="160x120", track_types={1: "video"},
        )
        self.assertIn("[0:a]", " ".join(command))

    def test_separate_music_track_keeps_video_audio(self):
        # Music is a DIFFERENT file on A1 (not a paired import): the video
        # clip's own sound must stay in the mix, and muting the music
        # track must silence only the music.
        music = make_clip(
            self.root / "music880.mp4", audio="tone", frequency=880
        )
        clips = [
            clip("v", self.tone, 0, 1000, track=1),
            clip("m", music, 0, 1000, track=2),
        ]
        command, _duration, _warnings = self.renderer.prepare(
            clips, self.root / "sep_music.mp4", fps=10, resolution="160x120",
            track_types={1: "video", 2: "audio"},
        )
        joined = " ".join(command)
        self.assertIn("[0:a]", joined)
        self.assertIn("[1:a]", joined)

        muted_command, _duration, _warnings = self.renderer.prepare(
            clips, self.root / "sep_music_muted.mp4", fps=10,
            resolution="160x120", muted_tracks=(2,),
            track_types={1: "video", 2: "audio"},
        )
        joined = " ".join(muted_command)
        self.assertIn("[0:a]", joined)
        self.assertNotIn("[1:a]", joined)
        self.assertNotIn("anullsrc", joined)


class TestClipNormalization(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.dummy = self.root / "dummy.mp4"
        self.dummy.write_bytes(b"video")

    def tearDown(self):
        self.temp.cleanup()

    def test_speed_and_invalid_bounds(self):
        clips = [
            clip("speed", self.dummy, 0, 1000, speed=9.0),
            clip("zero", self.dummy, 1000, 0, in_ms=5, out_ms=5),
        ]
        usable, warnings = normalize_clips(clips)
        self.assertEqual(len(usable), 1)
        self.assertEqual(usable[0].speed, 4.0)
        self.assertEqual(usable[0].duration_ms, 250)
        self.assertTrue(any("invalid" in w for w in warnings))

    def test_muted_track_and_transition_fades(self):
        clips = [
            clip("a", self.dummy, 0, 1000),
            clip("b", self.dummy, 1000, 1000, track=1),
            clip("c", self.dummy, 2000, 1000, track=2),
        ]
        transitions = [
            {
                "kind": "crossfade", "duration_ms": 300,
                "from_id": "a", "to_id": "b", "track_index": 0,
            }
        ]
        usable, warnings = normalize_clips(clips, muted_tracks=[2], transitions=transitions)
        self.assertEqual([c.id for c in usable], ["a", "b"])
        by_id = {c.id: c for c in usable}
        self.assertEqual(by_id["a"].fade_out_ms, 300)
        self.assertEqual(by_id["b"].fade_in_ms, 300)
        self.assertTrue(any("muted" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()
