"""Tests for Qt-free preview command generation and real raw-frame decoding."""

import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

try:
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

from src.core.preview_command import (
    black_frame_bytes,
    build_composed_preview_command,
    build_preview_command,
    normalize_mode,
    preview_dimensions,
)
from src.core.preview_timeline import ClipMapping
from src.core.sequence_renderer import SequenceRenderer
from src.core.undo import TimelineState

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"


def mapping(path: Path, source_ms: int = 0, out_ms: int = 1000, speed: float = 1.0):
    return ClipMapping(
        id="preview",
        path=str(path),
        track_index=0,
        track_type="video",
        start_ms=0,
        duration_ms=1000,
        in_point_ms=0,
        out_point_ms=out_ms,
        speed=speed,
        source_ms=source_ms,
        source_frame=source_ms // 33,
        timeline_ms=source_ms,
        volume=1.0,
        opacity=1.0,
        hidden=False,
    )


class TestPreviewCommand(unittest.TestCase):
    def test_modes_and_dimensions(self):
        self.assertEqual(normalize_mode("1/2"), "half")
        self.assertEqual(normalize_mode("QUARTER"), "quarter")
        self.assertEqual(preview_dimensions("1920x1080", "full"), (1920, 1080))
        self.assertEqual(preview_dimensions("1920x1080", "half"), (960, 540))
        self.assertEqual(preview_dimensions("1920x1080", "quarter"), (480, 270))
        self.assertEqual(preview_dimensions("1281x721", "half"), (640, 360))

    def test_frame_pacing_flag_matches_ffmpeg_capability(self):
        from src.core.preview_command import _fps_mode_args

        self.assertEqual(
            _fps_mode_args("ffmpeg-missing-binary"), ["-vsync", "0"]
        )
        if not HAS_FFMPEG:
            self.skipTest("ffmpeg is not available")
        help_text = subprocess.run(
            [FFMPEG, "-hide_banner", "-h", "full"],
            capture_output=True,
            timeout=20,
        ).stdout.decode("utf-8", "replace")
        expected = (
            ["-fps_mode", "passthrough"]
            if "-fps_mode" in help_text
            else ["-vsync", "0"]
        )
        self.assertEqual(_fps_mode_args(FFMPEG), expected)

    def test_command_contains_seek_speed_and_raw_output(self):
        command = build_preview_command(
            mapping(Path("clip.mp4"), source_ms=1000, out_ms=2000, speed=2.0),
            fps=30,
            resolution="320x240",
            mode="half",
            ffmpeg_bin="ffmpeg-test",
            frame_limit=5,
        )
        self.assertEqual(command.argv[0], "ffmpeg-test")
        self.assertIn("-ss", command.argv)
        self.assertEqual(command.argv[command.argv.index("-ss") + 1], "1.000")
        self.assertIn("-t", command.argv)
        self.assertEqual(command.argv[command.argv.index("-t") + 1], "0.500")
        self.assertIn("-frames:v", command.argv)
        self.assertEqual(command.argv[-2], "5")
        self.assertEqual(command.argv[-1], "pipe:1")
        vf = command.argv[command.argv.index("-vf") + 1]
        self.assertIn("setpts=(PTS-STARTPTS)/2.000000", vf)
        self.assertIn("fps=30.000000", vf)
        self.assertIn("scale=160:120", vf)
        self.assertEqual(command.width, 160)
        self.assertEqual(command.height, 120)
        self.assertEqual(command.frame_size, 160 * 120 * 3)

    def test_black_gap_frames(self):
        black = black_frame_bytes(8, 6, 2)
        self.assertEqual(len(black), 8 * 6 * 3 * 2)
        self.assertEqual(set(black), {0})


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestRealRawFramePreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.red = cls.root / "red.mp4"
        cls.two_color = cls.root / "red_blue.mp4"
        run = lambda args: subprocess.run(
            args, capture_output=True, check=True, timeout=60
        )
        run(
            [
                FFMPEG, "-y", "-f", "lavfi",
                "-i", "color=c=red:s=64x48:r=10:d=1",
                "-c:v", "libx264", "-preset", "ultrafast",
                "-pix_fmt", "yuv420p", str(cls.red),
            ]
        )
        run(
            [
                FFMPEG, "-y",
                "-f", "lavfi", "-i", "color=c=red:s=64x48:r=10:d=1",
                "-f", "lavfi", "-i", "color=c=blue:s=64x48:r=10:d=1",
                "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
                "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast",
                "-pix_fmt", "yuv420p", str(cls.two_color),
            ]
        )

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def decode(self, command, expected_frames):
        result = subprocess.run(
            command.argv, capture_output=True, timeout=60, check=False
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace")[-800:])
        self.assertEqual(
            len(result.stdout), expected_frames * command.frame_size
        )
        return [
            result.stdout[i * command.frame_size : (i + 1) * command.frame_size]
            for i in range(expected_frames)
        ]

    def test_real_frames_have_correct_dimensions_and_color(self):
        command = build_preview_command(
            mapping(self.red), fps=10, resolution="64x48", frame_limit=3
        )
        frames = self.decode(command, 3)
        red, green, blue = frames[0][0], frames[0][1], frames[0][2]
        self.assertGreater(red, 180)
        self.assertLess(green, 80)
        self.assertLess(blue, 80)

    def test_speed_two_still_decodes_frames(self):
        command = build_preview_command(
            mapping(self.red, out_ms=1000, speed=2.0),
            fps=10,
            resolution="64x48",
            frame_limit=3,
        )
        frames = self.decode(command, 3)
        self.assertGreater(frames[0][0], 180)
        self.assertLess(frames[0][2], 80)

    def test_seek_and_frame_order(self):
        command = build_preview_command(
            mapping(self.two_color, source_ms=1000, out_ms=2000),
            fps=10,
            resolution="64x48",
            frame_limit=1,
        )
        frames = self.decode(command, 1)
        red, green, blue = frames[0][0], frames[0][1], frames[0][2]
        self.assertLess(red, 80)
        self.assertLess(green, 80)
        self.assertGreater(blue, 150)

        whole = build_preview_command(
            mapping(self.two_color, source_ms=0, out_ms=2000),
            fps=10,
            resolution="64x48",
            frame_limit=15,
        )
        frames = self.decode(whole, 15)
        self.assertGreater(frames[0][0], 180)
        self.assertLess(frames[0][2], 80)
        self.assertLess(frames[14][0], 80)
        self.assertGreater(frames[14][2], 150)

    def test_ffmpeg_process_can_be_terminated(self):
        command = build_preview_command(
            mapping(self.two_color, source_ms=0, out_ms=2000),
            fps=10,
            resolution="64x48",
        )
        process = subprocess.Popen(
            command.argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
        )
        try:
            self.assertIsNotNone(process.stdout)
            self.assertEqual(len(process.stdout.read(command.frame_size)), command.frame_size)
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            if process.stdout is not None:
                process.stdout.close()
        self.assertIsNotNone(process.poll())


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestComposedPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        for color in ("red", "green", "blue"):
            subprocess.run(
                [
                    FFMPEG, "-y", "-f", "lavfi",
                    "-i", f"color=c={color}:s=64x48:r=10:d=1",
                    "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", str(cls.root / f"{color}.mp4"),
                ],
                capture_output=True,
                check=True,
                timeout=60,
            )
        cls.renderer = SequenceRenderer(
            FFMPEG, shutil.which("ffprobe") or "ffprobe"
        )

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def clip(self, clip_id, color, start, track, opacity=1.0, speed=1.0, in_ms=0):
        duration = 1000 if speed == 1.0 else int(1000 / speed)
        return {
            "id": clip_id,
            "name": color,
            "path": str(self.root / f"{color}.mp4"),
            "start": start,
            "duration": duration,
            "track_index": track,
            "in_point_ms": in_ms,
            "out_point_ms": in_ms + 1000,
            "speed": speed,
            "opacity": opacity,
            "pos_x": 0,
            "pos_y": 0,
        }

    def decode_command(self, command, frames=1):
        result = subprocess.run(
            command.argv, capture_output=True, timeout=60, check=False
        )
        self.assertEqual(
            result.returncode, 0, result.stderr.decode("utf-8", "replace")[-800:]
        )
        self.assertEqual(len(result.stdout), frames * command.frame_size)
        return [
            result.stdout[i * command.frame_size : (i + 1) * command.frame_size]
            for i in range(frames)
        ]

    def preview_frame(self, state, frame, defaults=None):
        command = build_composed_preview_command(
            state,
            frame,
            10,
            "64x48",
            "full",
            frame_limit=1,
            defaults=defaults,
        )
        return self.decode_command(command, 1)[0]

    def assert_frames_match(self, preview, exported, label):
        """Compare RGB samples; 40/255 absorbs H.264 export variance."""
        for index, (actual, expected) in enumerate(zip(preview[:3], exported[:3])):
            self.assertLessEqual(
                abs(actual - expected), 40, (label, index, preview[:3], exported[:3])
            )

    def long_clip(self, clip_id, color, duration_ms):
        path = self.root / f"{color}_{duration_ms}.mp4"
        if not path.exists():
            subprocess.run(
                [
                    FFMPEG, "-y", "-v", "error", "-f", "lavfi",
                    "-i", (
                        f"color=c={color}:s=64x48:r=10:"
                        f"d={duration_ms / 1000.0:.3f}"
                    ),
                    "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", str(path),
                ],
                capture_output=True,
                check=True,
                timeout=60,
            )
        clip = self.clip(clip_id, color, 0, 0)
        clip["path"] = str(path)
        clip["duration"] = duration_ms
        clip["out_point_ms"] = duration_ms
        return clip

    def export_frame(
        self, clips, frame, track_types, transitions=None, defaults=None
    ):
        output = self.root / f"export_{frame}_{len(clips)}.mp4"
        ok, message = self.renderer.render(
            clips,
            output,
            fps=10,
            resolution="64x48",
            track_types=track_types,
            transitions=transitions,
            defaults=defaults,
        )
        self.assertTrue(ok, message)
        result = subprocess.run(
            [
                FFMPEG, "-v", "error", "-i", str(output),
                "-ss", f"{frame / 10.0:.3f}", "-frames:v", "1",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
            ],
            capture_output=True,
            check=True,
            timeout=60,
        )
        return result.stdout[: 64 * 48 * 3]

    def test_global_effect_defaults_reach_filters(self):
        state = TimelineState(clips=[self.clip("base", "red", 0, 0)])
        command = build_composed_preview_command(
            state,
            0,
            10,
            "64x48",
            "full",
            frame_limit=1,
            defaults={
                "grade": {"brightness": 0.5},
                "text_style": {"text": "HELLO"},
            },
        )
        argv = " ".join(command.argv)
        self.assertIn("eq=brightness=0.5", argv)
        self.assertIn("drawtext=text='HELLO'", argv)

    def test_two_video_tracks_match_export_frame(self):
        # Track 0 is the top UI row (V2): green must win over red here.
        clips = [
            self.clip("base", "red", 0, 1),
            self.clip("top", "green", 0, 0),
        ]
        state = TimelineState(clips=clips)
        command = build_composed_preview_command(
            state, 5, 10, "64x48", "full", frame_limit=1
        )
        preview = self.decode_command(command, 1)[0]
        exported = self.export_frame(clips, 5, {0: "video", 1: "video"})
        for actual, expected in zip(preview[:9], exported[:9]):
            self.assertLessEqual(abs(actual - expected), 40, (preview[:9], exported[:9]))
        self.assertGreater(preview[1], 80)

    def test_three_overlapping_clips_and_opacity(self):
        # Track 0 on top; all three blend, none is fully covered away.
        clips = [
            self.clip("a", "red", 0, 2),
            self.clip("b", "green", 0, 1, opacity=0.5),
            self.clip("c", "blue", 0, 0, opacity=0.5),
        ]
        state = TimelineState(clips=clips)
        command = build_composed_preview_command(
            state, 5, 10, "64x48", "full", frame_limit=1
        )
        frame = self.decode_command(command, 1)[0]
        self.assertNotEqual(tuple(frame[:3]), (255, 0, 0))
        self.assertGreater(max(frame[:3]), 10)

    def test_gap_is_black(self):
        clips = [
            self.clip("a", "red", 0, 0),
            self.clip("b", "blue", 2000, 0),
        ]
        state = TimelineState(clips=clips)
        command = build_composed_preview_command(
            state, 45, 10, "64x48", "full", frame_limit=1
        )
        frame = self.decode_command(command, 1)[0]
        self.assertEqual(set(frame), {0})

    def test_hidden_track_excluded_from_preview_rendering(self):
        clips = [
            self.clip("base", "red", 0, 1),
            self.clip("hidden", "green", 0, 0),
        ]
        state = TimelineState(clips=clips, hidden_tracks=[0])
        command = build_composed_preview_command(
            state, 5, 10, "64x48", "full", frame_limit=1
        )
        frame = self.decode_command(command, 1)[0]
        # Only the visible red base clip renders; the hidden green track
        # contributes nothing (previously this asserted the opposite).
        self.assertGreater(frame[0], 80)
        self.assertLess(max(frame[1::3]), 80)

    def test_transition_does_not_break_preview(self):
        clips = [
            self.clip("a", "red", 0, 0),
            self.clip("b", "green", 600, 0),
        ]
        state = TimelineState(
            clips=clips,
            transitions=[
                {
                    "kind": "crossfade",
                    "duration_ms": 400,
                    "from_id": "a",
                    "to_id": "b",
                    "track_index": 0,
                }
            ],
        )
        command = build_composed_preview_command(
            state, 8, 10, "64x48", "full", frame_limit=1
        )
        frame = self.decode_command(command, 1)[0]
        self.assertGreater(max(frame[:3]), 10)

    def test_transition_mid_frame_matches_export(self):
        clips = [
            self.clip("a", "red", 0, 0),
            self.clip("b", "green", 600, 0),
        ]
        transitions = [
            {
                "kind": "crossfade",
                "duration_ms": 400,
                "from_id": "a",
                "to_id": "b",
                "track_index": 0,
            }
        ]
        state = TimelineState(clips=clips, transitions=transitions)
        command = build_composed_preview_command(
            state, 8, 10, "64x48", "full", frame_limit=1
        )
        self.assertNotIn("xfade", " ".join(command.argv))
        preview = self.decode_command(command, 1)[0]
        exported = self.export_frame(clips, 8, {0: "video"}, transitions)
        for actual, expected in zip(preview[:3], exported[:3]):
            self.assertLessEqual(abs(actual - expected), 40, (preview[:3], exported[:3]))
        self.assertGreater(preview[0], 80)
        self.assertGreater(preview[1], 30)

    def test_source_fade_out_mid_frame_fades_to_black(self):
        clip = self.clip("a", "red", 0, 0)
        state = TimelineState(
            clips=[clip],
            transitions=[
                {
                    "kind": "crossfade",
                    "duration_ms": 400,
                    "from_id": "a",
                    "to_id": "missing",
                    "track_index": 0,
                }
            ],
        )
        bright = self.decode_command(
            build_composed_preview_command(
                state, 5, 10, "64x48", "full", frame_limit=1
            ),
            1,
        )[0]
        mid = self.decode_command(
            build_composed_preview_command(
                state, 8, 10, "64x48", "full", frame_limit=1
            ),
            1,
        )[0]
        self.assertGreater(bright[0], 200)
        self.assertLess(mid[0], 180)
        self.assertGreater(mid[0], 80)

    def test_continuous_command_runs_past_ten_seconds(self):
        clips = [
            self.clip("a", "red", 0, 0),
            self.clip("b", "green", 12000, 0),
        ]
        state = TimelineState(clips=clips)
        command = build_composed_preview_command(
            state, 0, 10, "64x48", "full", frame_limit=None, continuous=True
        )
        argv = " ".join(command.argv)
        self.assertNotIn("-frames:v", argv)
        self.assertGreaterEqual(command.duration_ms, 13000)

    def test_continuous_stream_decodes_past_ten_seconds(self):
        long_clip = self.root / "long.mp4"
        subprocess.run(
            [
                FFMPEG, "-y", "-f", "lavfi",
                "-i", "color=c=red:s=64x48:r=5:d=12",
                "-c:v", "libx264", "-preset", "ultrafast",
                "-pix_fmt", "yuv420p", str(long_clip),
            ],
            capture_output=True,
            check=True,
            timeout=60,
        )
        clip = self.clip("long", "long", 0, 0)
        clip["path"] = str(long_clip)
        clip["duration"] = 12000
        clip["out_point_ms"] = 12000
        state = TimelineState(clips=[clip])
        command = build_composed_preview_command(
            state, 0, 5, "64x48", "full", frame_limit=None, continuous=True
        )
        result = subprocess.run(command.argv, capture_output=True, timeout=120, check=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace")[-800:])
        frames = len(result.stdout) // command.frame_size
        self.assertGreaterEqual(frames, 60)
        self.assertGreater(result.stdout[0], 200)

    def test_continuous_command_boundary_frame(self):
        clips = [self.clip("a", "red", 0, 0)]
        state = TimelineState(clips=clips)
        command = build_composed_preview_command(
            state, 0, 10, "64x48", "full", frame_limit=None, continuous=True
        )
        result = subprocess.run(command.argv, capture_output=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace")[-800:])
        self.assertEqual(len(result.stdout) % command.frame_size, 0)
        frames = len(result.stdout) // command.frame_size
        self.assertGreaterEqual(frames, 10)
        self.assertGreater(result.stdout[0], 200)
        last = result.stdout[(frames - 1) * command.frame_size : frames * command.frame_size]
        self.assertGreater(last[0], 200)

    def test_continuous_stream_crosses_clip_boundary(self):
        clips = [
            self.clip("a", "red", 0, 0),
            self.clip("b", "green", 1000, 0),
        ]
        state = TimelineState(clips=clips)
        command = build_composed_preview_command(
            state, 0, 10, "64x48", "full", frame_limit=None, continuous=True
        )
        result = subprocess.run(command.argv, capture_output=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace")[-800:])
        frames = [
            result.stdout[i * command.frame_size : (i + 1) * command.frame_size]
            for i in range(len(result.stdout) // command.frame_size)
        ]
        self.assertGreaterEqual(len(frames), 20)
        self.assertGreater(frames[8][0], 200)
        self.assertGreater(frames[12][1], 80)

    def test_grade_defaults_match_export(self):
        grades = {
            "brightness": 0.25,
            "contrast": 1.2,
            "saturation": 0.8,
            "vibrance": 0.3,
            "warmth": 0.2,
            "tint": -0.1,
        }
        clip = self.clip("a", "red", 0, 0)
        defaults = {"grade": grades}
        preview = self.preview_frame(TimelineState(clips=[clip]), 5, defaults)
        exported = self.export_frame([clip], 5, {0: "video"}, defaults=defaults)
        self.assert_frames_match(preview, exported, "grade")
        self.assertGreater(preview[0], 200)

    def test_chroma_key_matches_export(self):
        base = self.clip("base", "red", 0, 1)
        top = self.clip("top", "green", 0, 0)
        top["chroma"] = {
            "enabled": True,
            "color": "green",
            "similarity": 0.2,
            "blend": 0.05,
        }
        state = TimelineState(clips=[base, top])
        preview = self.preview_frame(state, 5)
        exported = self.export_frame([base, top], 5, {0: "video", 1: "video"})
        self.assert_frames_match(preview, exported, "chroma")
        self.assertGreater(preview[0], 80)
        self.assertLess(preview[1], 80)

    def test_text_timing_matches_export_after_seek(self):
        clip = self.long_clip("a", "red", 3000)
        style = {
            "text": "HI",
            "preset": "centered",
            "position": "center",
            "size": 24,
            "color": "white",
            "start_sec": 0.5,
            "end_sec": 2.0,
        }
        defaults = {"text_style": style}
        state = TimelineState(clips=[clip])
        preview = self.preview_frame(state, 10, defaults)
        exported = self.export_frame([clip], 10, {0: "video"}, defaults=defaults)
        self.assert_frames_match(preview, exported, "text-timing")
        # Sample a small patch around the centre: the exact centre pixel can
        # be an anti-aliased edge (grey) depending on the resolved font.
        greens = [
            preview[(y * 64 + x) * 3 + 1]
            for y in range(20, 29)
            for x in range(26, 39)
        ]
        self.assertGreater(max(greens), 150)

    def test_opacity_and_position_match_export(self):
        base = self.clip("base", "red", 0, 1)
        top = self.clip("top", "green", 0, 0, opacity=0.5)
        top["pos_x"] = 8
        top["pos_y"] = 6
        state = TimelineState(clips=[base, top])
        preview = self.preview_frame(state, 5)
        exported = self.export_frame([base, top], 5, {0: "video", 1: "video"})
        self.assert_frames_match(preview, exported, "opacity-position")
        center = (10 * 64 + 10) * 3
        self.assertGreater(preview[center + 1], 30)

    def test_overlay_transition_fade_matches_export(self):
        first = self.clip("a", "red", 0, 1)
        second = self.clip("b", "green", 600, 0)
        transitions = [
            {
                "kind": "crossfade",
                "duration_ms": 400,
                "from_id": "a",
                "to_id": "b",
                "track_index": 0,
            }
        ]
        state = TimelineState(clips=[first, second], transitions=transitions)
        preview = self.preview_frame(state, 8)
        exported = self.export_frame(
            [first, second],
            8,
            {0: "video", 1: "video"},
            transitions=transitions,
        )
        self.assert_frames_match(preview, exported, "overlay-fade")
        self.assertGreater(preview[0], 30)
        self.assertGreater(preview[1], 30)

    def test_combined_effects_match_export(self):
        clip = self.long_clip("a", "red", 2000)
        clip["opacity"] = 0.8
        defaults = {
            "grade": {"brightness": 0.1, "saturation": 1.2},
            "text_style": {
                "text": "OK",
                "preset": "centered",
                "position": "top",
                "size": 20,
                "color": "white",
            },
        }
        state = TimelineState(clips=[clip])
        preview = self.preview_frame(state, 10, defaults)
        exported = self.export_frame([clip], 10, {0: "video"}, defaults=defaults)
        self.assert_frames_match(preview, exported, "combined")

    def test_preview_resolution_modes(self):
        clips = [self.clip("a", "red", 0, 0)]
        state = TimelineState(clips=clips)
        for mode, expected in (("full", (64, 48)), ("half", (32, 24)), ("quarter", (16, 12))):
            command = build_composed_preview_command(
                state, 5, 10, "64x48", mode, frame_limit=1
            )
            self.assertEqual((command.width, command.height), expected)
        large = build_composed_preview_command(
            state, 5, 10, "1920x1080", "half", frame_limit=1
        )
        self.assertEqual((large.width, large.height), (960, 540))


if __name__ == "__main__":
    unittest.main()
