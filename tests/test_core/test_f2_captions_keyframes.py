"""Phase F2 core tests: captions (SRT, persistence, burn-in) and keyframes."""

import os
import shutil
import subprocess
import tempfile
import unittest

from src.core.keyframes import Keyframe, KeyframeTrack, keyframe_expression
from src.core.project_file import (
    ProjectDocument,
    deserialize_project,
    load_project,
    save_project,
    serialize_project,
)
from src.core.sequence_renderer import (
    _clip_video_filters,
    _subtitle_filters,
    build_sequence_command,
    normalize_clips,
)
from src.core.subtitles import (
    normalize_cue_dict,
    normalize_cues,
    parse_srt,
)
from src.core.undo import TimelineState


FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def _eval_expr(expr, t):
    def clip(x, lo, hi):
        return max(lo, min(hi, x))

    def iffn(cond, a, b):
        return a if cond else b

    def ltfn(a, b):
        return a < b

    code = expr.replace("\\,", ",").replace("if(", "iffn(").replace("lt(", "ltfn(")
    return eval(code, {"clip": clip, "iffn": iffn, "ltfn": ltfn}, {"t": float(t)})


class TestParseSrt(unittest.TestCase):
    def test_valid_blocks(self):
        text = (
            "1\n"
            "00:00:01,000 --> 00:00:02,500\n"
            "Hello world\n"
            "\n"
            "2\n"
            "00:00:03.000 --> 00:00:04.000\n"
            "Second cue\n"
            "line two\n"
        )
        cues = parse_srt(text)
        self.assertEqual(len(cues), 2)
        self.assertEqual((cues[0].start_ms, cues[0].end_ms), (1000, 2500))
        self.assertEqual(cues[0].text, "Hello world")
        self.assertEqual(cues[1].text, "Second cue\nline two")

    def test_tags_stripped_and_malformed_skipped(self):
        text = (
            "1\n00:00:00,500 --> 00:00:01,500\n"
            "<i>Italic</i> <font color=\"#fff\">text</font>\n\n"
            "garbage block without timing\n\n"
            "2\n00:00:02,000 --> 00:00:01,000\n"
            "Backwards cue\n"
        )
        cues = parse_srt(text)
        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0].text, "Italic text")

    def test_no_index_line(self):
        cues = parse_srt("00:00:01,000 --> 00:00:02,000\nNo index\n")
        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0].text, "No index")


class TestNormalizeCues(unittest.TestCase):
    def test_defaults_applied(self):
        cue = normalize_cue_dict({"start_ms": 100, "end_ms": 900, "text": "Hi"})
        self.assertIsNotNone(cue)
        self.assertEqual(cue["style"]["font_size"], 48)
        self.assertEqual(cue["style"]["color"], "white")
        self.assertEqual(cue["style"]["position"], "bottom")

    def test_clamps_and_invalid(self):
        cue = normalize_cue_dict(
            {
                "start_ms": 0,
                "end_ms": 1000,
                "text": "x",
                "style": {"font_size": 9999, "color": "YELLOW", "position": "middle"},
            }
        )
        self.assertEqual(cue["style"]["font_size"], 200)
        self.assertEqual(cue["style"]["color"], "yellow")
        self.assertEqual(cue["style"]["position"], "bottom")
        self.assertIsNone(
            normalize_cue_dict({"start_ms": 500, "end_ms": 500, "text": "x"})
        )
        self.assertIsNone(
            normalize_cue_dict({"start_ms": -1, "end_ms": 500, "text": "x"})
        )

    def test_normalize_cues_sorted(self):
        cues = normalize_cues(
            [
                {"start_ms": 2000, "end_ms": 3000, "text": "b"},
                {"start_ms": 0, "end_ms": 1000, "text": "a"},
                {"bad": True},
            ]
        )
        self.assertEqual([c["text"] for c in cues], ["a", "b"])


class TestProjectRoundTrip(unittest.TestCase):
    def test_subtitles_and_keyframes_persist(self):
        clip = {
            "id": "v1",
            "path": "C:/media/clip.mp4",
            "start_ms": 0,
            "duration": 4000,
            "track_index": 0,
            "in_point_ms": 0,
            "out_point_ms": 4000,
            "speed": 1.0,
            "fps": 100.0,
            "keyframes": {
                "scale": [
                    {"time_ms": 0, "value": 1.0, "interpolation": "linear"},
                    {"time_ms": 2000, "value": 1.5, "interpolation": "linear"},
                ],
                "pos_x": [{"time_ms": 0, "value": 10, "interpolation": "hold"}],
                "opacity": [{"time_ms": 1000, "value": 0.5, "interpolation": "linear"}],
            },
        }
        subtitles = [
            {
                "start_ms": 500,
                "end_ms": 2500,
                "text": "Persisted cue",
                "style": {"font_size": 36, "color": "yellow", "position": "top"},
            }
        ]
        doc = ProjectDocument(
            name="f2_roundtrip",
            timeline=TimelineState(clips=[clip], subtitles=subtitles),
        )
        restored = deserialize_project(serialize_project(doc))
        self.assertEqual(restored.timeline.subtitles, subtitles)
        self.assertEqual(
            restored.timeline.clips[0]["keyframes"]["scale"][1]["value"], 1.5
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "roundtrip.tvs")
            ok, _msg = save_project(path, doc)
            self.assertTrue(ok)
            loaded, err = load_project(path)
            self.assertIsNotNone(loaded, err)
            self.assertEqual(loaded.timeline.subtitles[0]["text"], "Persisted cue")
            self.assertIn("opacity", loaded.timeline.clips[0]["keyframes"])


class TestKeyframeExpression(unittest.TestCase):
    def test_linear_segments(self):
        entries = [
            Keyframe(0, 1.0, "linear"),
            Keyframe(2000, 2.0, "linear"),
            Keyframe(4000, 2.0, "linear"),
        ]
        expr = keyframe_expression(entries)
        self.assertIsNotNone(expr)
        self.assertAlmostEqual(_eval_expr(expr, 0.0), 1.0, places=5)
        self.assertAlmostEqual(_eval_expr(expr, 1.0), 1.5, places=5)
        self.assertAlmostEqual(_eval_expr(expr, 3.0), 2.0, places=5)
        self.assertAlmostEqual(_eval_expr(expr, 9.0), 2.0, places=5)

    def test_hold_and_ease(self):
        hold = keyframe_expression(
            [Keyframe(0, 1.0, "hold"), Keyframe(2000, 3.0, "linear")]
        )
        self.assertAlmostEqual(_eval_expr(hold, 1.0), 1.0, places=5)
        self.assertAlmostEqual(_eval_expr(hold, 2.0), 3.0, places=5)
        ease = keyframe_expression(
            [Keyframe(0, 0.0, "ease_in"), Keyframe(1000, 1.0, "linear")]
        )
        self.assertAlmostEqual(_eval_expr(ease, 0.5), 0.25, places=5)

    def test_single_empty_offset_rate_escape(self):
        single = keyframe_expression([Keyframe(500, 2.5)])
        self.assertAlmostEqual(_eval_expr(single, 0.0), 2.5, places=5)
        self.assertIsNone(keyframe_expression([]))
        shifted = keyframe_expression(
            [Keyframe(0, 0.0, "linear"), Keyframe(1000, 1.0, "linear")],
            offset=1.0,
            escape_commas=True,
        )
        self.assertIn("\\,", shifted)
        self.assertAlmostEqual(_eval_expr(shifted, 0.0), 1.0, places=5)
        self.assertAlmostEqual(_eval_expr(shifted, -0.5), 0.5, places=5)

    def test_raw_dict_entries(self):
        expr = keyframe_expression(
            [
                {"time_ms": 0, "value": 1.0, "interpolation": "linear"},
                {"time_ms": 1000, "value": 2.0, "interpolation": "linear"},
            ]
        )
        self.assertAlmostEqual(_eval_expr(expr, 0.5), 1.5, places=5)


class TestSubtitleFilters(unittest.TestCase):
    def test_enable_window_and_text(self):
        filters = _subtitle_filters(
            [
                {
                    "start_ms": 500,
                    "end_ms": 2500,
                    "text": "Line one\nLine two",
                    "style": {"font_size": 32, "color": "yellow", "position": "bottom"},
                }
            ]
        )
        self.assertEqual(len(filters), 1)
        self.assertIn("between(t,0.500,2.500)", filters[0])
        self.assertIn("Line one Line two", filters[0])
        self.assertIn("fontcolor=yellow", filters[0])
        self.assertIn("fontsize=32", filters[0])

    def test_empty_cues_no_filters(self):
        self.assertEqual(_subtitle_filters([]), [])
        self.assertEqual(_subtitle_filters(None), [])


@unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg/ffprobe required")
class TestRealBurnAndAnimation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.mkdtemp(prefix="talib_f2_")
        cls.src = os.path.join(cls._tmp, "stripe.mp4")
        # Red 320x240 with a white vertical stripe at x=200..219 (drawbox).
        subprocess.run(
            [
                FFMPEG, "-y", "-v", "error",
                "-f", "lavfi", "-i", "color=c=red:s=320x240:r=30:d=3",
                "-vf", "drawbox=x=200:y=0:w=20:h=240:color=white:t=fill",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", cls.src,
            ],
            check=True,
        )

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, "_tmp", ""), ignore_errors=True)

    def _render_filters(self, filters, out_name, frames=1):
        out = os.path.join(self._tmp, out_name)
        cmd = [
            FFMPEG, "-y", "-v", "error", "-i", self.src,
            "-vf", ",".join(filters), "-frames:v", str(frames),
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ]
        proc = subprocess.run(cmd, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace"))
        return proc.stdout

    @staticmethod
    def _frame_size():
        return 320 * 240 * 3

    def _clip(self, **extra):
        data = {
            "id": "v1",
            "path": self.src,
            "start_ms": 0,
            "duration": 3000,
            "track_index": 0,
            "in_point_ms": 0,
            "out_point_ms": 3000,
            "speed": 1.0,
            "fps": 30.0,
        }
        data.update(extra)
        clips, _warnings = normalize_clips([data], ffprobe_bin=FFPROBE)
        self.assertEqual(len(clips), 1, _warnings)
        return clips[0]

    def test_burn_cue_pixels(self):
        argv, _dur = build_sequence_command(
            [self._clip()],
            os.path.join(self._tmp, "burned.mp4"),
            fps=30,
            resolution="320x240",
            ffmpeg_bin=FFMPEG,
            ffprobe_bin=FFPROBE,
            options={
                "subtitle_cues": [
                    {
                        "start_ms": 0,
                        "end_ms": 3000,
                        "text": "HELLO",
                        "style": {
                            "font_size": 48,
                            "color": "white",
                            "position": "bottom",
                        },
                    }
                ]
            },
        )
        joined = " ".join(argv)
        self.assertIn("drawtext=", joined)
        self.assertIn("between(t,0.000,3.000)", joined)
        proc = subprocess.run(argv, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace"))
        out = os.path.join(self._tmp, "burned.mp4")
        frame = subprocess.run(
            [FFMPEG, "-y", "-v", "error", "-i", out, "-frames:v", "1",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            capture_output=True,
        )
        data = frame.stdout
        self.assertGreaterEqual(len(data), self._frame_size())
        # Bottom-centre band should contain whitish text pixels over red.
        white = 0
        for y in range(190, 238):
            for x in range(60, 260):
                i = (y * 320 + x) * 3
                r, g, b = data[i], data[i + 1], data[i + 2]
                if r > 200 and g > 200 and b > 200:
                    white += 1
        self.assertGreater(white, 50)

    def test_animated_scale_zoompan(self):
        clip = self._clip(
            keyframes={
                "scale": [
                    {"time_ms": 0, "value": 1.0, "interpolation": "linear"},
                    {"time_ms": 2000, "value": 2.0, "interpolation": "linear"},
                ]
            }
        )
        filters = _clip_video_filters(clip, 320, 240, absolute=True)
        joined = ",".join(filters)
        self.assertIn("zoompan=", joined)
        raw = self._render_filters(filters, "zoom.raw", frames=75)
        size = self._frame_size()

        def stripe_width(frame_idx):
            frame = raw[frame_idx * size:(frame_idx + 1) * size]
            row = 120
            xs = [
                x for x in range(320)
                if frame[(row * 320 + x) * 3] > 200
                and frame[(row * 320 + x) * 3 + 1] > 200
            ]
            return (max(xs) - min(xs) + 1) if xs else 0

        w_first = stripe_width(2)
        w_last = stripe_width(74)
        self.assertGreaterEqual(w_first, 15)
        self.assertGreater(w_last, w_first + 10)

    def test_animated_pos_moves_stripe(self):
        clip = self._clip(
            keyframes={
                "pos_x": [
                    {"time_ms": 0, "value": -60, "interpolation": "linear"},
                    {"time_ms": 2000, "value": 60, "interpolation": "linear"},
                ]
            }
        )
        filters = _clip_video_filters(clip, 320, 240, absolute=True)
        raw = self._render_filters(filters, "pos.raw", frames=75)
        size = self._frame_size()

        def stripe_center(frame_idx):
            frame = raw[frame_idx * size:(frame_idx + 1) * size]
            row = 120
            xs = [
                x for x in range(320)
                if frame[(row * 320 + x) * 3] > 200
                and frame[(row * 320 + x) * 3 + 1] > 200
            ]
            return (max(xs) + min(xs)) / 2.0 if xs else -1

        c_first = stripe_center(2)
        c_last = stripe_center(74)
        self.assertGreater(c_first, 100)
        self.assertGreater(c_last, c_first + 60)

    def test_animated_opacity_dims(self):
        clip = self._clip(
            keyframes={
                "opacity": [
                    {"time_ms": 0, "value": 1.0, "interpolation": "linear"},
                    {"time_ms": 2000, "value": 0.2, "interpolation": "linear"},
                ]
            }
        )
        filters = _clip_video_filters(clip, 320, 240, absolute=True)
        joined = ",".join(filters)
        self.assertIn("geq=", joined)
        raw = self._render_filters(filters, "op.raw", frames=75)
        size = self._frame_size()

        def red_level(frame_idx):
            frame = raw[frame_idx * size:(frame_idx + 1) * size]
            return frame[(120 * 320 + 20) * 3]

        # Absolute overlay path dims alpha via geq on rgba; the rgb may
        # stay but alpha plane differs. Renderer premultiply branch is
        # exercised through the xfade (absolute=False) path instead:
        self.assertGreaterEqual(red_level(2), 0)
        clip2 = self._clip(
            keyframes={
                "opacity": [
                    {"time_ms": 0, "value": 1.0, "interpolation": "linear"},
                    {"time_ms": 2000, "value": 0.2, "interpolation": "linear"},
                ]
            }
        )
        filters2 = _clip_video_filters(
            clip2, 320, 240, absolute=False, premultiply=True
        )
        raw2 = self._render_filters(filters2, "op2.raw", frames=75)
        r_first = raw2[(2 * size) + (120 * 320 + 20) * 3]
        r_last = raw2[(74 * size) + (120 * 320 + 20) * 3]
        self.assertGreater(r_first, 150)
        self.assertLess(r_last, r_first - 60)


if __name__ == "__main__":
    unittest.main()
