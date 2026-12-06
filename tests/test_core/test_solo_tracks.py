"""Solo-track regression tests (QA item: solo button).

With solo active, only soloed audio tracks sound (export and preview);
other audio tracks are silent, video tracks are unaffected, multiple
tracks may be soloed, and clearing solo restores normal mixing. A muted
track stays silent even when soloed. Levels are measured with the real
ffmpeg ``volumedetect`` mean on deterministic generated media.
"""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.core.preview_audio import audio_segments
from src.core.sequence_renderer import SequenceRenderer
from src.core.undo import TimelineState

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"

TRACK_TYPES = {1: "video", 2: "audio", 3: "audio"}


def run(*args: str) -> str:
    result = subprocess.run(list(args), capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise AssertionError((result.stderr or result.stdout)[-1200:])
    return result.stdout.strip()


def mean_volume(path) -> float:
    result = subprocess.run(
        [FFMPEG, "-v", "info", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, check=False,
    )
    match = re.search(r"mean_volume:\s*(-?[0-9.]+) dB", result.stderr + result.stdout)
    if match is None:
        raise AssertionError("mean_volume not reported")
    return float(match.group(1))


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestSoloTracks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)

        def make(name, audio):
            path = cls.root / name
            run(
                FFMPEG, "-y", "-f", "lavfi",
                "-i", "color=c=white:s=160x120:r=10:d=1",
                "-f", "lavfi", "-i", audio,
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest", str(path),
            )
            return path

        cls.tone440 = make(
            "tone440.mp4", "sine=frequency=440:sample_rate=44100:duration=1"
        )
        cls.tone880_half = make(
            "tone880_half.mp4",
            "sine=frequency=880:sample_rate=44100:duration=1,volume=0.5",
        )
        cls.silence = make(
            "silence.mp4", "anullsrc=channel_layout=mono:sample_rate=44100"
        )
        cls.renderer = SequenceRenderer(FFMPEG, FFPROBE)
        cls.level_440 = mean_volume(cls.tone440)
        cls.level_880h = mean_volume(cls.tone880_half)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def clip(self, clip_id, path, track):
        return {
            "id": clip_id,
            "name": Path(path).name,
            "path": str(path),
            "start": 0,
            "duration": 1000,
            "track_index": track,
            "in_point_ms": 0,
            "out_point_ms": 1000,
            "speed": 1.0,
            "volume": 1.0,
        }

    def base_clips(self):
        # Silent video clip + A1 tone440 + A2 quieter tone880.
        return [
            self.clip("v1", self.silence, 1),
            self.clip("a1", self.tone440, 2),
            self.clip("a2", self.tone880_half, 3),
        ]

    def render_mean(self, name, clips, **kwargs) -> float:
        output = self.root / f"{name}.mp4"
        ok, message = self.renderer.render(
            clips, output, fps=10, resolution="160x120",
            track_types=TRACK_TYPES, **kwargs,
        )
        self.assertTrue(ok, message)
        return mean_volume(output)

    def segment_tracks(self, clips, muted=(), solo=()):
        state = TimelineState(
            clips=clips, muted_tracks=list(muted), solo_tracks=list(solo)
        )
        segments, _warnings = audio_segments(state, 0, 10, 1000, TRACK_TYPES, FFPROBE)
        return {segment.track_index for segment in segments}

    def test_solo_isolates_export_levels(self):
        clips = self.base_clips()
        no_solo = self.render_mean("nosolo", clips)
        solo_a1 = self.render_mean("solo_a1", clips, solo_tracks=(2,))
        solo_a2 = self.render_mean("solo_a2", clips, solo_tracks=(3,))
        solo_both = self.render_mean("solo_both", clips, solo_tracks=(2, 3))

        self.assertAlmostEqual(solo_a1, self.level_440, delta=0.6)
        self.assertAlmostEqual(solo_a2, self.level_880h, delta=0.6)
        # Both tracks audible is clearly louder than either alone, and
        # soloing both matches the no-solo mix.
        self.assertGreater(no_solo, solo_a1 + 0.5)
        self.assertAlmostEqual(solo_both, no_solo, delta=0.3)

    def test_muted_soloed_track_stays_silent(self):
        level = self.render_mean(
            "solo_muted", self.base_clips(), muted_tracks=(2,), solo_tracks=(2,)
        )
        # A1 muted (and A2 not soloed) -> nothing audible.
        self.assertLess(level, -80.0)

    def test_solo_preview_segments(self):
        clips = self.base_clips()
        paired = [
            self.clip("v1", self.tone440, 1),
            self.clip("a1", self.tone440, 2),
            self.clip("a2", self.tone880_half, 3),
        ]
        self.assertEqual(self.segment_tracks(clips, solo=(2,)), {1, 2})
        self.assertEqual(self.segment_tracks(clips, solo=(3,)), {1, 3})
        self.assertEqual(self.segment_tracks(clips, solo=(2, 3)), {1, 2, 3})
        self.assertEqual(self.segment_tracks(clips), {1, 2, 3})
        self.assertEqual(self.segment_tracks(clips, muted=(2,), solo=(2,)), {1})
        # Paired file: soloing the music track must not resurrect the
        # video clip's embedded copy of the paired file.
        self.assertEqual(self.segment_tracks(paired, solo=(3,)), {3})
        self.assertEqual(self.segment_tracks(paired, solo=(2,)), {2})

    def test_solo_paired_export(self):
        paired = [
            self.clip("v1", self.tone440, 1),
            self.clip("a1", self.tone440, 2),
            self.clip("a2", self.tone880_half, 3),
        ]
        solo_music = self.render_mean("pair_solo_a2", paired, solo_tracks=(3,))
        solo_paired = self.render_mean("pair_solo_a1", paired, solo_tracks=(2,))
        self.assertAlmostEqual(solo_music, self.level_880h, delta=0.6)
        self.assertAlmostEqual(solo_paired, self.level_440, delta=0.6)


if __name__ == "__main__":
    unittest.main()
