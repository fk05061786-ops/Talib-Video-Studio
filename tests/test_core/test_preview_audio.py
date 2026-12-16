"""Headless tests for preview audio mixing (Phase 3C M4)."""

import array
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from src.core.preview_audio import (
    AudioSegment,
    PcmStreamBuffer,
    audio_segments,
    build_preview_audio_command,
)
from src.core.undo import TimelineState

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"


def clip(path, *, start=0, duration=1000, in_point=0, out_point=1000,
         speed=1.0, volume=1.0, track=0, fade_in=0, fade_out=0):
    return {
        "id": f"clip_{track}_{start}",
        "path": str(path),
        "start": start,
        "duration": duration,
        "in_point_ms": in_point,
        "out_point_ms": out_point,
        "speed": speed,
        "volume": volume,
        "track_index": track,
        "fade_in_ms": fade_in,
        "fade_out_ms": fade_out,
    }


def state(clips, muted=()):
    return TimelineState(clips=clips, muted_tracks=list(muted))


def peak(data: bytes) -> int:
    samples = array.array("h")
    samples.frombytes(data)
    return max((abs(value) for value in samples), default=0)


class TestPcmStreamBuffer(unittest.TestCase):
    def test_roundtrip_and_partial_reads(self):
        buffer = PcmStreamBuffer(max_bytes=8)
        self.assertTrue(buffer.write(b"abcdef"))
        self.assertEqual(buffer.read(2), b"ab")
        self.assertEqual(buffer.read(10), b"cdef")
        self.assertEqual(buffer.buffered_bytes, 0)

    def test_write_blocks_until_read(self):
        buffer = PcmStreamBuffer(max_bytes=4)
        self.assertTrue(buffer.write(b"1234"))
        results = []

        def writer():
            results.append(buffer.write(b"5678"))

        thread = threading.Thread(target=writer)
        thread.start()
        thread.join(0.2)
        self.assertTrue(thread.is_alive())
        self.assertEqual(buffer.read(4), b"1234")
        thread.join(1.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(results, [True])
        self.assertEqual(buffer.read(4), b"5678")

    def test_close_wakes_blocked_writer(self):
        buffer = PcmStreamBuffer(max_bytes=4)
        self.assertTrue(buffer.write(b"1234"))
        results = []

        def writer():
            results.append(buffer.write(b"5678"))

        thread = threading.Thread(target=writer)
        thread.start()
        thread.join(0.2)
        self.assertTrue(thread.is_alive())
        buffer.close()
        thread.join(1.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(results, [False])
        self.assertTrue(buffer.closed)


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestPreviewAudioMixing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.tone = cls.root / "tone.wav"
        cls.tone_quiet = cls.root / "tone_quiet.wav"
        subprocess.run(
            [
                FFMPEG, "-y", "-v", "error", "-f", "lavfi",
                "-i", "sine=frequency=440:duration=2", "-ar", "48000",
                "-ac", "2", str(cls.tone),
            ],
            check=True,
        )
        subprocess.run(
            [
                FFMPEG, "-y", "-v", "error", "-f", "lavfi",
                "-i", "sine=frequency=440:duration=2", "-ar", "48000",
                "-ac", "2", "-af", "volume=0.25", str(cls.tone_quiet),
            ],
            check=True,
        )
        cls.video_only = cls.root / "video_only.mp4"
        subprocess.run(
            [
                FFMPEG, "-y", "-v", "error", "-f", "lavfi",
                "-i", "testsrc=size=160x120:rate=30:duration=2",
                "-pix_fmt", "yuv420p", str(cls.video_only),
            ],
            check=True,
        )
        cls.video_audio = cls.root / "video_audio.mp4"
        subprocess.run(
            [
                FFMPEG, "-y", "-v", "error",
                "-f", "lavfi", "-i", "testsrc=size=160x120:rate=30:duration=2",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                "-shortest", "-pix_fmt", "yuv420p", str(cls.video_audio),
            ],
            check=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_command(self, command):
        result = subprocess.run(command.argv, capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        return result.stdout

    def test_single_audio_clip_is_audible(self):
        data = state([clip(self.tone)])
        segments, warnings = audio_segments(
            data, 0, 30, 1000, {0: "audio"}, FFPROBE
        )
        self.assertEqual(warnings, [])
        self.assertEqual(len(segments), 1)
        command = build_preview_audio_command(segments, 1000)
        self.assertEqual(command.segment_count, 1)
        pcm = self.run_command(command)
        self.assertLessEqual(abs(len(pcm) - command.expected_bytes), 4800)
        self.assertGreater(peak(pcm), 1000)

    def test_empty_timeline_is_silence(self):
        segments, _ = audio_segments(state([]), 0, 30, 1000, {}, FFPROBE)
        self.assertEqual(segments, [])
        command = build_preview_audio_command(segments, 1000)
        self.assertEqual(command.segment_count, 0)
        pcm = self.run_command(command)
        self.assertLessEqual(abs(len(pcm) - command.expected_bytes), 4800)
        self.assertEqual(peak(pcm), 0)

    def test_muted_track_is_excluded(self):
        data = state([clip(self.tone)], muted=(0,))
        segments, _ = audio_segments(data, 0, 30, 1000, {0: "audio"}, FFPROBE)
        self.assertEqual(segments, [])

    def test_gain_scales_amplitude(self):
        loud_segments, _ = audio_segments(
            state([clip(self.tone)]), 0, 30, 1000, {0: "audio"}, FFPROBE
        )
        quiet_segments, _ = audio_segments(
            state([clip(self.tone_quiet)]), 0, 30, 1000, {0: "audio"}, FFPROBE
        )
        loud = peak(self.run_command(build_preview_audio_command(loud_segments, 1000)))
        quiet = peak(self.run_command(build_preview_audio_command(quiet_segments, 1000)))
        self.assertGreater(loud, quiet)
        self.assertAlmostEqual(quiet / loud, 0.25, delta=0.05)

    def test_global_volume_default_applies(self):
        data = state([clip(self.tone)])
        data.clips[0].pop("volume")
        segments, _ = audio_segments(
            data, 0, 30, 1000, {0: "audio"}, FFPROBE,
            defaults={"volume": 0.5},
        )
        self.assertEqual(segments[0].gain, 0.5)

    def test_video_without_audio_is_excluded(self):
        segments, _ = audio_segments(
            state([clip(self.video_only)]), 0, 30, 1000, {0: "video"}, FFPROBE
        )
        self.assertEqual(segments, [])

    def test_video_with_audio_is_included(self):
        segments, _ = audio_segments(
            state([clip(self.video_audio)]), 0, 30, 1000, {0: "video"}, FFPROBE
        )
        self.assertEqual(len(segments), 1)

    def test_paired_video_audio_clips_do_not_double(self):
        # Same file on video + audio tracks: only the audio-track segment
        # survives (paired imports must not double preview audio).
        segments, _ = audio_segments(
            state([
                clip(self.video_audio, track=0),
                clip(self.video_audio, track=1),
            ]),
            0, 30, 1000, {0: "video", 1: "audio"}, FFPROBE,
        )
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0].track_index, 1)

    def test_muted_audio_track_also_suppresses_video_audio(self):
        segments, _ = audio_segments(
            state(
                [
                    clip(self.video_audio, track=0),
                    clip(self.video_audio, track=1),
                ],
                muted=(1,),
            ),
            0, 30, 1000, {0: "video", 1: "audio"}, FFPROBE,
        )
        self.assertEqual(segments, [])

    def test_separate_music_track_does_not_suppress_video_audio(self):
        # Music is a DIFFERENT file on the audio track (not a paired
        # import): both the video clip's own sound and the music are
        # audible, and muting the music silences only the music.
        clips = [
            clip(self.video_audio, track=0),
            clip(self.tone, track=1),
        ]
        segments, _ = audio_segments(
            state(clips), 0, 30, 1000, {0: "video", 1: "audio"}, FFPROBE,
        )
        self.assertEqual({s.track_index for s in segments}, {0, 1})

        segments, _ = audio_segments(
            state(clips, muted=(1,)),
            0, 30, 1000, {0: "video", 1: "audio"}, FFPROBE,
        )
        self.assertEqual([s.track_index for s in segments], [0])

    def test_offset_keeps_leading_silence(self):
        data = state([clip(self.tone, start=500, duration=1000)])
        segments, _ = audio_segments(data, 0, 30, 1000, {0: "audio"}, FFPROBE)
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0].timeline_offset_ms, 500)
        command = build_preview_audio_command(segments, 1000)
        pcm = self.run_command(command)
        half = int(round(0.45 * command.sample_rate)) * command.bytes_per_frame
        self.assertEqual(peak(pcm[:half]), 0)
        self.assertGreater(peak(pcm[-half:]), 1000)

    def test_command_uses_speed_gain_fades_and_delay(self):
        segment = AudioSegment(
            clip_id="c",
            path=str(self.tone),
            source_start_ms=0,
            source_duration_ms=1000,
            timeline_offset_ms=250,
            timeline_duration_ms=500,
            speed=2.0,
            gain=0.5,
            fade_in_ms=100,
            fade_out_ms=100,
            track_index=0,
        )
        command = build_preview_audio_command([segment], 1000)
        filters = command.argv[command.argv.index("-filter_complex") + 1]
        self.assertIn("atempo=2.000000", filters)
        self.assertIn("volume=0.500000", filters)
        self.assertIn("afade=t=in", filters)
        self.assertIn("afade=t=out", filters)
        self.assertIn("adelay=250|250", filters)
        self.assertIn("amix=inputs=1", filters)

    def test_expected_bytes_matches_geometry(self):
        command = build_preview_audio_command([], 500)
        self.assertEqual(command.sample_rate, 48000)
        self.assertEqual(command.channels, 2)
        self.assertEqual(command.expected_bytes, 24000 * 4)


if __name__ == "__main__":
    unittest.main()
