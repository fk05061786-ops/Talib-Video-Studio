"""Phase W3: audio denoise / 3-band EQ / auto-ducking core tests.

Builder identity and ranges, export filtergraph wiring, ducking graph,
real FFmpeg renders (EQ band response, afftdn RMS reduction, sidechain
ducking), preview-audio behaviour, and .tvs persistence.
"""

import math
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

from src.core.audio_fx import (
    build_3band_eq_filters,
    build_audio_fx_filters,
    build_denoise_filter,
    build_duck_filter,
    build_eq_filters,
    build_equalizer_filters,
    clamp_duck_amount_db,
    clamp_eq_db,
    denoise_params_for_strength,
    duck_ratio_for_amount,
    preview_audio_fx_filters,
)
from src.core.preview_audio import AudioSegment, build_preview_audio_command
from src.core.preview_timeline import ClipMapping, normalize_preview_clips, timeline_revision
from src.core.project_file import ProjectDocument, load_project, save_project
from src.core.sequence_renderer import (
    build_3band_eq_filters as renderer_eq,
    build_denoise_filter as renderer_denoise,
    build_sequence_command,
    normalize_clips,
)
from src.core.undo import TimelineState

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"


def run(*args):
    result = subprocess.run(list(args), capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise AssertionError((result.stderr or result.stdout)[-1200:])
    return result.stdout.strip()


def rms_of(path, t0=0.0, t1=None):
    with wave.open(str(path)) as wav:
        rate = wav.getframerate()
        channels = wav.getnchannels()
        frames = wav.readframes(wav.getnframes())
    values = struct.unpack("<" + "h" * (len(frames) // 2), frames)
    if channels > 1:
        values = values[::channels]
    start = int(t0 * rate)
    end = len(values) if t1 is None else int(t1 * rate)
    segment = values[start:end]
    if not segment:
        return 0.0
    return math.sqrt(sum(v * v for v in segment) / len(segment)) / 32768.0


def peak_of(path):
    with wave.open(str(path)) as wav:
        frames = wav.readframes(wav.getnframes())
    values = struct.unpack("<" + "h" * (len(frames) // 2), frames)
    return max((abs(v) for v in values), default=0) / 32768.0


def audio_clip(path, clip_id, track_index, start=0, span=2000, **extra):
    data = {
        "id": clip_id,
        "name": Path(str(path)).name,
        "path": str(path),
        "start": start,
        "duration": span,
        "track_index": track_index,
        "track_type": "audio",
        "in_point_ms": 0,
        "out_point_ms": span,
        "fps": 10,
    }
    data.update(extra)
    return data


TRACK_TYPES = {1: "audio", 2: "audio"}


class TestBuilders(unittest.TestCase):
    def test_identity_builders_empty(self):
        self.assertEqual(build_audio_fx_filters(), [])
        self.assertEqual(build_audio_fx_filters(False, 50, 0, 0, 0), [])
        self.assertEqual(build_audio_fx_filters(True, 0, 0, 0, 0), [])
        self.assertEqual(build_eq_filters(0, 0, 0), [])
        self.assertEqual(build_denoise_filter(False, 80), "")
        self.assertEqual(build_denoise_filter(True, 0), "")
        self.assertEqual(preview_audio_fx_filters(True, 80, 0, 0, 0), [])

    def test_denoise_mapping_in_range_and_monotonic(self):
        previous = None
        for strength in (0, 10, 25, 50, 75, 100, 150):
            nr, nf, rf = denoise_params_for_strength(strength)
            self.assertTrue(0.01 <= nr <= 97.0, (strength, nr))
            self.assertTrue(-80.0 <= nf <= -20.0, (strength, nf))
            self.assertTrue(-80.0 <= rf <= -20.0, (strength, rf))
            if previous is not None:
                for before, now in zip(previous, (nr, nf, rf)):
                    self.assertGreaterEqual(now, before)
            previous = (nr, nf, rf)
        self.assertEqual(denoise_params_for_strength(50), (48.5, -32.5, -29.0))

    def test_denoise_filter_shape(self):
        filt = build_denoise_filter(True, 50)
        self.assertTrue(filt.startswith("afftdn=nr=48.50:nf=-32.50:rf=-29.00"))
        hundred = build_denoise_filter(True, 100)
        self.assertIn("nr=97.00", hundred)
        self.assertIn("nf=-20.00", hundred)

    def test_eq_filters_skip_zero_and_clamp(self):
        self.assertEqual(
            build_eq_filters(6, 0, -3),
            ["bass=gain=6.00:frequency=100", "treble=gain=-3.00:frequency=3000"],
        )
        self.assertEqual(
            build_eq_filters(0, 5, 0),
            ["equalizer=frequency=1000:width_type=o:width=1:gain=5.00"],
        )
        clamped = build_eq_filters(99, -99, 12)
        self.assertIn("bass=gain=12.00", clamped[0])
        self.assertIn("gain=-12.00", clamped[1])
        self.assertEqual(clamp_eq_db(-99), -12.0)
        self.assertEqual(build_3band_eq_filters(1, 2, 3), build_eq_filters(1, 2, 3))
        self.assertEqual(build_equalizer_filters(1, 2, 3), build_eq_filters(1, 2, 3))
        self.assertEqual(renderer_eq(1, 2, 3), build_eq_filters(1, 2, 3))
        self.assertEqual(renderer_denoise(True, 50), build_denoise_filter(True, 50))

    def test_duck_ratio_and_filter(self):
        self.assertEqual(duck_ratio_for_amount(-12), 5.8)
        self.assertEqual(duck_ratio_for_amount(-6), 3.4)
        self.assertEqual(duck_ratio_for_amount(-24), 10.6)
        self.assertEqual(duck_ratio_for_amount(0), 1.0)
        self.assertEqual(duck_ratio_for_amount(5), 1.0)  # positive clamps to 0 dB
        self.assertEqual(clamp_duck_amount_db(-99), -24.0)
        filt = build_duck_filter(-12)
        self.assertIn("sidechaincompress=threshold=0.05:ratio=5.80", filt)
        self.assertIn("attack=20:release=250:makeup=1", filt)

    def test_preview_filters_eq_only(self):
        filters = preview_audio_fx_filters(True, 90, 6, 0, 0)
        self.assertEqual(filters, ["bass=gain=6.00:frequency=100"])
        self.assertNotIn("afftdn", " ".join(filters))


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestRendererWiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.src = Path(cls._tmp.name) / "tone.wav"
        run(FFMPEG, "-y", "-f", "lavfi", "-i",
            "sine=frequency=440:sample_rate=48000,volume=2", "-t", "2",
            "-c:a", "pcm_s16le", str(cls.src))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _command(self, dicts):
        usable, warnings = normalize_clips(dicts, track_types=TRACK_TYPES)
        self.assertTrue(usable, warnings)
        command, _dur = build_sequence_command(
            usable, "out.wav", fps=10, resolution="64x48",
            audio_clips={clip.id: True for clip in usable},
            options={"audio_only": True, "audio_codec": "pcm_s16le"},
        )
        return usable, " ".join(command)

    def test_normalize_parses_and_clamps(self):
        usable, _chain = self._command([audio_clip(
            self.src, "a", 1, denoise_enabled="true", denoise_strength=250,
            eq_bass_db=99, eq_mid_db=-99, eq_treble_db=3.5,
            duck_under_dialogue=True, duck_amount_db=-99,
        )])
        clip = usable[0]
        self.assertTrue(clip.denoise_enabled)
        self.assertEqual(clip.denoise_strength, 100.0)
        self.assertEqual(clip.eq_bass_db, 12.0)
        self.assertEqual(clip.eq_mid_db, -12.0)
        self.assertEqual(clip.eq_treble_db, 3.5)
        self.assertTrue(clip.duck_under_dialogue)
        self.assertEqual(clip.duck_amount_db, -24.0)

    def test_normalize_defaults(self):
        usable, _chain = self._command([audio_clip(self.src, "a", 1)])
        clip = usable[0]
        self.assertFalse(clip.denoise_enabled)
        self.assertEqual(clip.denoise_strength, 50.0)
        self.assertEqual((clip.eq_bass_db, clip.eq_mid_db, clip.eq_treble_db), (0.0, 0.0, 0.0))
        self.assertFalse(clip.duck_under_dialogue)
        self.assertEqual(clip.duck_amount_db, -12.0)

    def test_identity_graph_no_audio_fx(self):
        _usable, chain = self._command([audio_clip(self.src, "a", 1)])
        _usable2, chain2 = self._command([audio_clip(
            self.src, "a", 1, denoise_enabled=False, denoise_strength=50,
            eq_bass_db=0, eq_mid_db=0, eq_treble_db=0,
            duck_under_dialogue=False, duck_amount_db=-12,
        )])
        self.assertEqual(chain, chain2)
        for token in ("afftdn", "bass=", "equalizer=", "treble=", "sidechaincompress"):
            self.assertNotIn(token, chain)

    def test_denoise_and_eq_in_graph(self):
        _usable, chain = self._command([audio_clip(
            self.src, "a", 1, denoise_enabled=True, denoise_strength=50,
            eq_bass_db=6, eq_treble_db=-3,
        )])
        self.assertIn("afftdn=nr=48.50:nf=-32.50:rf=-29.00", chain)
        self.assertIn("bass=gain=6.00:frequency=100", chain)
        self.assertIn("treble=gain=-3.00:frequency=3000", chain)

    def test_duck_graph_requires_dialogue_and_music(self):
        dialogue = audio_clip(self.src, "dlg", 1, span=4000, out_point_ms=4000)
        music = audio_clip(
            self.src, "mus", 2, span=4000, out_point_ms=4000,
            duck_under_dialogue=True, duck_amount_db=-12,
        )
        _usable, chain = self._command([dialogue, music])
        self.assertIn("sidechaincompress=threshold=0.05:ratio=5.80", chain)
        self.assertIn("[duckkey]", chain)
        self.assertIn("asplit=2[dialogue][duckkey]", chain)

        # Duck lane alone: no dialogue to key on -> plain amix, no dangling sidechain.
        _usable, alone = self._command([music])
        self.assertNotIn("sidechaincompress", alone)
        # Duck off: historical plain amix.
        plain_music = audio_clip(self.src, "mus", 2, span=4000, out_point_ms=4000)
        _usable, plain = self._command([dialogue, plain_music])
        self.assertNotIn("sidechaincompress", plain)
        self.assertNotIn("duckkey", plain)

    def test_preview_audio_eq_no_denoise_and_identity(self):
        def segment(**extra):
            base = dict(
                clip_id="c", path=str(self.src), source_start_ms=0,
                source_duration_ms=2000, timeline_offset_ms=0,
                timeline_duration_ms=2000, speed=1.0, gain=1.0,
                fade_in_ms=0, fade_out_ms=0, track_index=1,
            )
            base.update(extra)
            return AudioSegment(**base)

        plain = " ".join(build_preview_audio_command([segment()], 2000).argv)
        for token in ("afftdn", "bass=", "equalizer=", "sidechaincompress"):
            self.assertNotIn(token, plain)

        eq = " ".join(build_preview_audio_command(
            [segment(denoise_enabled=True, denoise_strength=90, eq_bass_db=6)], 2000
        ).argv)
        self.assertIn("bass=gain=6.00", eq)
        self.assertNotIn("afftdn", eq)  # denoise bypassed in live preview

        ducked = " ".join(build_preview_audio_command(
            [segment(clip_id="d"), segment(clip_id="m", track_index=2,
                                            duck_under_dialogue=True)], 2000
        ).argv)
        self.assertIn("sidechaincompress", ducked)

    def test_preview_timeline_normalize_and_revision(self):
        raw = {
            "id": "p1", "path": str(self.src), "track_index": 1,
            "start": 0, "duration": 2000, "in_point_ms": 0, "out_point_ms": 2000,
            "denoise_enabled": True, "denoise_strength": 80,
            "eq_bass_db": 4, "duck_under_dialogue": True, "duck_amount_db": -18,
        }
        clips, warnings = normalize_preview_clips(
            TimelineState(clips=[raw]), fps=10, track_types={1: "audio"})
        self.assertEqual(warnings, [])
        self.assertTrue(clips[0]["denoise_enabled"])
        self.assertEqual(clips[0]["denoise_strength"], 80.0)
        self.assertEqual(clips[0]["eq_bass_db"], 4.0)
        self.assertTrue(clips[0]["duck_under_dialogue"])
        self.assertEqual(clips[0]["duck_amount_db"], -18.0)

        plain = TimelineState(clips=[{
            "id": "p1", "path": str(self.src), "track_index": 1,
            "start": 0, "duration": 2000, "in_point_ms": 0, "out_point_ms": 2000,
        }])
        fx = TimelineState(clips=[dict(raw)])
        self.assertNotEqual(timeline_revision(plain), timeline_revision(fx))

        mapping = ClipMapping(
            id="p1", path=str(self.src), track_index=1, track_type="audio",
            start_ms=0, duration_ms=2000, in_point_ms=0, out_point_ms=2000,
            speed=1.0, source_ms=0, source_frame=0, timeline_ms=0,
            volume=1.0, opacity=1.0, hidden=False, eq_mid_db=3.0,
        )
        self.assertEqual(mapping.eq_mid_db, 3.0)


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestRealFFmpegRenders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls._tmp.name)
        cls.hiss = tmp / "hiss.wav"
        run(FFMPEG, "-y", "-f", "lavfi", "-i",
            "anoisesrc=color=white:amplitude=0.05:sample_rate=48000", "-t", "2",
            "-c:a", "pcm_s16le", str(cls.hiss))
        cls.tone440 = tmp / "tone440.wav"
        run(FFMPEG, "-y", "-f", "lavfi", "-i",
            "sine=frequency=440:sample_rate=48000,volume=4", "-t", "2",
            "-c:a", "pcm_s16le", str(cls.tone440))
        cls.tones = {}
        for name, freq in (("low60", 60), ("mid1000", 1000), ("high6000", 6000)):
            path = tmp / f"{name}.wav"
            run(FFMPEG, "-y", "-f", "lavfi", "-i",
                f"sine=frequency={freq}:sample_rate=48000,volume=2", "-t", "2",
                "-c:a", "pcm_s16le", str(path))
            cls.tones[name] = path
        cls.music = tmp / "music.wav"
        run(FFMPEG, "-y", "-f", "lavfi", "-i",
            "sine=frequency=220:sample_rate=48000,volume=2", "-t", "4",
            "-c:a", "pcm_s16le", str(cls.music))
        cls.dialogue = tmp / "dialogue.wav"
        # Silence 0-1s, loud 3 kHz "voice" 1-3s, silence 3-4s (single
        # stream with a time-windowed gain; multi-input concat stops at
        # the shortest lavfi input on this FFmpeg build).
        run(
            FFMPEG, "-y",
            "-f", "lavfi", "-i",
            "sine=frequency=3000:sample_rate=48000,"
            "volume=volume='4*between(t,1,3)':eval=frame",
            "-t", "4", "-c:a", "pcm_s16le", str(cls.dialogue),
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _render_audio(self, name, dicts):
        usable, warnings = normalize_clips(dicts, track_types=TRACK_TYPES)
        self.assertTrue(usable, warnings)
        out = Path(self._tmp.name) / name
        command, _dur = build_sequence_command(
            usable, out, fps=10, resolution="64x48",
            audio_clips={clip.id: True for clip in usable},
            options={"audio_only": True, "audio_codec": "pcm_s16le"},
        )
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr[-1200:])
        return out

    def test_denoise_reduces_hiss_and_preserves_tone(self):
        raw = rms_of(self.hiss)
        denoised50 = self._render_audio("hiss50.wav", [audio_clip(
            self.hiss, "h", 1, denoise_enabled=True, denoise_strength=50)])
        denoised100 = self._render_audio("hiss100.wav", [audio_clip(
            self.hiss, "h", 1, denoise_enabled=True, denoise_strength=100)])
        self.assertLess(rms_of(denoised50), raw * 0.5)
        self.assertLessEqual(rms_of(denoised100), rms_of(denoised50))

        tone_raw = rms_of(self.tone440)
        tone_denoised = self._render_audio("tone100.wav", [audio_clip(
            self.tone440, "t", 1, denoise_enabled=True, denoise_strength=100)])
        self.assertGreater(rms_of(tone_denoised), tone_raw * 0.85)

        identity = self._render_audio("hissid.wav", [audio_clip(self.hiss, "h", 1)])
        self.assertAlmostEqual(rms_of(identity), raw, delta=raw * 0.05)

    def test_eq_band_response(self):
        cases = (
            ("low60", {"eq_bass_db": 12}),
            ("mid1000", {"eq_mid_db": 12}),
            ("high6000", {"eq_treble_db": 12}),
        )
        for name, fx in cases:
            with self.subTest(name=name):
                src = self.tones[name]
                flat = self._render_audio(f"{name}_flat.wav", [audio_clip(src, "t", 1)])
                boosted = self._render_audio(
                    f"{name}_boost.wav", [audio_clip(src, "t", 1, **fx)])
                self.assertGreater(rms_of(boosted), rms_of(flat) * 1.5)

        # Boosting the wrong band must not inflate an unrelated tone much.
        wrong = self._render_audio("low60_treble.wav", [audio_clip(
            self.tones["low60"], "t", 1, eq_treble_db=12)])
        flat60 = self._render_audio("low60_flat2.wav", [audio_clip(
            self.tones["low60"], "t", 1)])
        self.assertLess(rms_of(wrong), rms_of(flat60) * 1.6)

        cut = self._render_audio("high6000_cut.wav", [audio_clip(
            self.tones["high6000"], "t", 1, eq_treble_db=-12)])
        flat6k = self._render_audio("high6000_flat2.wav", [audio_clip(
            self.tones["high6000"], "t", 1)])
        self.assertLess(rms_of(cut), rms_of(flat6k) * 0.6)

    def _lowpass_rms(self, path, t0, t1):
        filtered = Path(self._tmp.name) / ("lp_" + path.name)
        run(FFMPEG, "-y", "-i", str(path), "-af", "lowpass=f=800",
            "-c:a", "pcm_s16le", str(filtered))
        return rms_of(filtered, t0, t1)

    def test_ducking_lowers_music_during_dialogue(self):
        dialogue = audio_clip(self.dialogue, "dlg", 1, span=4000, out_point_ms=4000)
        music_duck = audio_clip(
            self.music, "mus", 2, span=4000, out_point_ms=4000,
            duck_under_dialogue=True, duck_amount_db=-12)
        music_plain = audio_clip(self.music, "mus", 2, span=4000, out_point_ms=4000)

        ducked_out = self._render_audio("ducked.wav", [dialogue, music_duck])
        plain_out = self._render_audio("unducked.wav", [dialogue, music_plain])

        intro = self._lowpass_rms(ducked_out, 0.2, 0.9)
        during = self._lowpass_rms(ducked_out, 1.5, 2.5)
        plain_during = self._lowpass_rms(plain_out, 1.5, 2.5)
        self.assertGreater(intro, 0.05)
        # Music (220 Hz band) drops clearly during dialogue but stays audible.
        self.assertLess(during, intro * 0.5)
        self.assertGreater(during, intro * 0.02)
        # Control render without ducking keeps the music level up.
        self.assertGreater(plain_during, during * 1.8)
        self.assertLessEqual(peak_of(ducked_out), 1.0)


class TestPersistence(unittest.TestCase):
    def test_tvs_roundtrip_audio_fx(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "proj.tvs"
            document = ProjectDocument(timeline=TimelineState(clips=[{
                "id": "w3", "path": "C:/scratch/src.wav", "start": 0,
                "duration": 2000, "track_index": 1,
                "in_point_ms": 0, "out_point_ms": 2000,
                "denoise_enabled": True, "denoise_strength": 75.0,
                "eq_bass_db": 6.0, "eq_mid_db": -3.0, "eq_treble_db": 2.0,
                "duck_under_dialogue": True, "duck_amount_db": -18.0,
            }]))
            ok, message = save_project(target, document)
            self.assertTrue(ok, message)
            loaded, message = load_project(target)
            self.assertIsNotNone(loaded, message)
            clip = loaded.timeline.clips[0]
            self.assertIs(clip["denoise_enabled"], True)
            self.assertEqual(clip["denoise_strength"], 75.0)
            self.assertEqual(clip["eq_bass_db"], 6.0)
            self.assertEqual(clip["eq_mid_db"], -3.0)
            self.assertEqual(clip["eq_treble_db"], 2.0)
            self.assertIs(clip["duck_under_dialogue"], True)
            self.assertEqual(clip["duck_amount_db"], -18.0)

    def test_old_clip_without_w3_keys_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "old.tvs"
            document = ProjectDocument(timeline=TimelineState(clips=[{
                "id": "old", "path": "C:/scratch/old.wav", "start": 0,
                "duration": 2000, "track_index": 1,
                "in_point_ms": 0, "out_point_ms": 2000,
            }]))
            ok, message = save_project(target, document)
            self.assertTrue(ok, message)
            loaded, message = load_project(target)
            self.assertIsNotNone(loaded, message)
            self.assertEqual(loaded.timeline.clips[0]["id"], "old")
            usable, _warnings = normalize_clips(
                loaded.timeline.clips, track_types={1: "audio"})
            self.assertEqual(usable, [])  # scratch path does not exist; parse-only below
            params = denoise_params_for_strength(50)
            self.assertEqual(params, (48.5, -32.5, -29.0))


if __name__ == "__main__":
    unittest.main()
