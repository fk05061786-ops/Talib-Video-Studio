"""Headless tests for Phase 3C M0 timeline preview mapping."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from src.core.preview_timeline import (
    ClipMapping,
    PreviewFrame,
    frame_cache_key,
    map_frame,
    map_ms,
    normalize_preview_clips,
    position_from_frame,
    position_from_ms,
    timeline_gaps,
    timeline_revision,
)
from src.core.timeline_ops import frame_from_ms, ms_from_frame
from src.core.undo import TimelineState

ROOT = Path(__file__).resolve().parents[2]


class PreviewMappingTestBase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.media = self.root / "clip.mp4"
        self.media.touch()

    def tearDown(self):
        self.temp.cleanup()

    def clip(
        self,
        clip_id: str,
        start: int,
        duration: int,
        track: int = 0,
        in_ms: int = 0,
        out_ms: int = None,
        speed: float = 1.0,
        path: Path = None,
        **extra,
    ) -> dict:
        data = {
            "id": clip_id,
            "name": f"{clip_id}.mp4",
            "path": str(path or self.media),
            "start": start,
            "duration": duration,
            "track_index": track,
            "in_point_ms": in_ms,
            "out_point_ms": out_ms if out_ms is not None else duration,
            "speed": speed,
        }
        data.update(extra)
        return data

    def state(self, clips, transitions=(), muted=(), hidden=()):
        return TimelineState(
            clips=list(clips),
            transitions=list(transitions),
            muted_tracks=list(muted),
            hidden_tracks=list(hidden),
        )


class TestPositionMapping(PreviewMappingTestBase):
    def test_position_from_frame_is_authoritative(self):
        position = position_from_frame(29, 30)
        self.assertEqual(position.frame, 29)
        self.assertEqual(position.ms, 967)
        self.assertEqual(position.frame_ms, 33)

    def test_position_from_ms_quantizes(self):
        position = position_from_ms(1010, 30)
        self.assertEqual(position.frame, 30)
        self.assertEqual(position.ms, 1000)

    def test_non_30_fps(self):
        frame = frame_from_ms(1000, 24)
        self.assertEqual(frame, 24)
        self.assertEqual(ms_from_frame(23, 24), 958)
        self.assertEqual(position_from_ms(1000, 24).frame, 24)


class TestActiveClips(PreviewMappingTestBase):
    def test_one_clip_at_first_frame(self):
        state = self.state([self.clip("a", 0, 1000)])
        result = map_frame(state, 0, 30)
        self.assertIsInstance(result, PreviewFrame)
        self.assertEqual(len(result.video_clips), 1)
        mapping = result.video_clips[0]
        self.assertIsInstance(mapping, ClipMapping)
        self.assertEqual(mapping.id, "a")
        self.assertEqual(mapping.source_ms, 0)
        self.assertEqual(mapping.source_frame, 0)

    def test_one_clip_at_final_valid_frame(self):
        state = self.state([self.clip("a", 0, 1000)])
        last = map_frame(state, 29, 30)
        self.assertEqual(len(last.video_clips), 1)
        self.assertEqual(last.video_clips[0].source_ms, 967)
        after = map_frame(state, 30, 30)
        self.assertEqual(after.video_clips, ())

    def test_two_consecutive_clips(self):
        state = self.state(
            [
                self.clip("a", 0, 1000),
                self.clip("b", 1000, 1000),
            ]
        )
        self.assertEqual(
            [item.id for item in map_frame(state, 29, 30).video_clips], ["a"]
        )
        self.assertEqual(
            [item.id for item in map_frame(state, 30, 30).video_clips], ["b"]
        )

    def test_timeline_gap(self):
        state = self.state(
            [
                self.clip("a", 0, 1000),
                self.clip("b", 2000, 1000),
            ]
        )
        gaps = timeline_gaps(state, 30)
        self.assertEqual(len(gaps), 1)
        self.assertEqual((gaps[0].start_ms, gaps[0].end_ms), (1000, 2000))
        result = map_frame(state, 45, 30)
        self.assertEqual(result.video_clips, ())
        self.assertIsNotNone(result.gap)
        self.assertEqual((result.gap.start_ms, result.gap.end_ms), (1000, 2000))
        self.assertEqual(map_frame(state, 60, 30).video_clips[0].id, "b")

    def test_non_zero_in_point(self):
        state = self.state(
            [self.clip("a", 0, 1000, in_ms=500, out_ms=1500)]
        )
        first = map_frame(state, 0, 30).video_clips[0]
        self.assertEqual(first.source_ms, 500)
        last = map_frame(state, 29, 30).video_clips[0]
        self.assertEqual(last.source_ms, 1467)
        self.assertEqual(map_frame(state, 30, 30).video_clips, ())

    def test_source_out_point_boundary(self):
        state = self.state(
            [self.clip("a", 0, 1000, in_ms=500, out_ms=1500)]
        )
        for frame in (0, 15, 29):
            mapping = map_frame(state, frame, 30).video_clips[0]
            self.assertLess(mapping.source_ms, mapping.out_point_ms)
        self.assertEqual(map_frame(state, 30, 30).video_clips, ())


class TestPlaybackSpeed(PreviewMappingTestBase):
    def test_half_speed(self):
        state = self.state(
            [self.clip("a", 0, 2000, in_ms=0, out_ms=1000, speed=0.5)]
        )
        result = map_frame(state, 59, 30)
        mapping = result.video_clips[0]
        self.assertEqual(mapping.speed, 0.5)
        self.assertEqual(mapping.source_ms, 967)
        self.assertEqual(mapping.source_frame, 29)
        self.assertTrue(any("clamped" in warning for warning in result.warnings))
        self.assertEqual(map_frame(state, 60, 30).video_clips, ())

    def test_double_speed(self):
        state = self.state(
            [self.clip("a", 0, 500, in_ms=0, out_ms=1000, speed=2.0)]
        )
        mapping = map_frame(state, 14, 30).video_clips[0]
        self.assertEqual(mapping.speed, 2.0)
        self.assertEqual(mapping.source_ms, 934)
        self.assertEqual(map_frame(state, 15, 30).video_clips, ())

    def test_speed_change_requires_frame_consistent_duration(self):
        state = self.state(
            [self.clip("a", 0, 1000, in_ms=0, out_ms=1000, speed=2.0)]
        )
        result = map_frame(state, 0, 30)
        self.assertEqual(result.video_clips[0].speed, 2.0)
        self.assertTrue(any("duration" in warning for warning in result.warnings))


class TestTrackSemantics(PreviewMappingTestBase):
    def test_muted_audio_track_is_excluded(self):
        video = self.clip("v", 0, 1000, track=0)
        audio = self.clip("a", 0, 1000, track=1)
        tracks = {1: "audio"}
        visible = self.state([video, audio])
        result = map_frame(visible, 0, 30, track_types=tracks)
        self.assertEqual(len(result.audio_clips), 1)

        muted = self.state(
            [video, audio], muted=(1,)
        )
        result = map_frame(muted, 0, 30, track_types=tracks)
        self.assertEqual(len(result.video_clips), 1)
        self.assertEqual(result.audio_clips, ())
        self.assertTrue(any("muted" in warning for warning in result.warnings))
        self.assertNotEqual(
            timeline_revision(visible), timeline_revision(muted)
        )

    def test_hidden_video_track_is_excluded(self):
        clip = self.clip("v", 0, 1000, track=0)
        visible = self.state([clip])
        hidden = self.state([clip], hidden=(0,))
        result = map_frame(hidden, 0, 30)
        self.assertEqual(result.video_clips, ())
        self.assertTrue(any("hidden" in warning for warning in result.warnings))
        self.assertFalse(map_frame(visible, 0, 30).video_clips[0].hidden)
        self.assertNotEqual(
            timeline_revision(visible), timeline_revision(hidden)
        )


class TestOverlapsAndTransitions(PreviewMappingTestBase):
    def setUp(self):
        super().setUp()
        self.first = self.clip("a", 0, 1000)
        self.second = self.clip("b", 600, 1000)
        self.transition = {
            "kind": "crossfade",
            "duration_ms": 400,
            "from_id": "a",
            "to_id": "b",
            "track_index": 0,
        }

    def test_two_overlapping_clips(self):
        state = self.state([self.first, self.second], [self.transition])
        result = map_frame(state, frame_from_ms(600, 30), 30)
        self.assertEqual(
            [item.id for item in result.video_clips], ["a", "b"]
        )

    def test_transition_progress(self):
        state = self.state([self.first, self.second], [self.transition])
        start = map_frame(state, frame_from_ms(600, 30), 30)
        middle = map_frame(state, frame_from_ms(800, 30), 30)
        end = map_frame(state, frame_from_ms(1000, 30), 30)

        for result in (start, middle, end):
            self.assertEqual(len(result.transitions), 1)
        self.assertAlmostEqual(start.transitions[0].progress, 0.0)
        self.assertAlmostEqual(middle.transitions[0].progress, 0.5)
        self.assertAlmostEqual(end.transitions[0].progress, 1.0)
        self.assertTrue(start.transitions[0].from_active)
        self.assertFalse(end.transitions[0].from_active)
        self.assertTrue(end.transitions[0].to_active)

    def test_unsupported_transition_kind_is_ignored(self):
        transition = dict(self.transition, kind="wipe")
        state = self.state([self.first, self.second], [transition])
        self.assertEqual(map_frame(state, 24, 30).transitions, ())


class TestKeysAndInvalidMedia(PreviewMappingTestBase):
    def test_stable_cache_and_revision_keys(self):
        first = self.state([self.clip("a", 0, 1000)])
        ordered = self.state(
            [self.clip("a", 0, 1000), self.clip("b", 1000, 1000)]
        )
        reordered = self.state(
            [self.clip("b", 1000, 1000), self.clip("a", 0, 1000)]
        )
        self.assertEqual(timeline_revision(first), timeline_revision(first.copy()))
        self.assertEqual(frame_cache_key(first, 0, 30), frame_cache_key(first, 0, 30))
        self.assertNotEqual(
            frame_cache_key(first, 0, 30), frame_cache_key(first, 1, 30)
        )
        self.assertNotEqual(
            frame_cache_key(first, 0, 30), frame_cache_key(first, 0, 30, "half")
        )
        self.assertEqual(timeline_revision(ordered), timeline_revision(reordered))
        self.assertNotEqual(timeline_revision(first), timeline_revision(ordered))

    def test_map_ms_quantizes_to_frame(self):
        state = self.state([self.clip("a", 0, 1000)])
        result = map_ms(state, 1010, 30)
        self.assertEqual(result.position.frame, 30)
        self.assertEqual(result.position.ms, 1000)

    def test_missing_media_is_skipped_with_warning(self):
        missing = self.clip("missing", 0, 1000, path=self.root / "missing.mp4")
        valid = self.clip("valid", 0, 1000)
        state = self.state([missing, valid])
        result = map_frame(state, 0, 30)
        self.assertEqual([item.id for item in result.video_clips], ["valid"])
        self.assertTrue(any("not found" in warning for warning in result.warnings))

    def test_invalid_clip_and_speed_policy(self):
        zero_duration = self.clip("zero", 0, 0)
        bad_bounds = self.clip("bounds", 1000, 1000, in_ms=100, out_ms=100)
        speed_zero = self.clip("speed", 0, 1000, speed=0)
        state = self.state([zero_duration, bad_bounds, speed_zero])
        result = map_frame(state, 0, 30)
        self.assertEqual([item.id for item in result.video_clips], ["speed"])
        self.assertEqual(result.video_clips[0].speed, 1.0)
        self.assertTrue(any("invalid speed" in warning for warning in result.warnings))
        self.assertTrue(
            any("invalid duration" in warning for warning in result.warnings)
        )

    def test_module_does_not_import_pyside6(self):
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        script = (
            "import sys; import src.core.preview_timeline; "
            "assert 'PySide6' not in sys.modules"
        )
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class TestM0RegressionFixes(PreviewMappingTestBase):
    def test_non_integer_29_97_fps(self):
        fps = 30000 / 1001
        state = self.state([self.clip("a", 0, 1000)])
        self.assertEqual(position_from_ms(1000, fps).frame, 30)
        self.assertEqual(position_from_ms(1000, fps).ms, 1001)
        self.assertEqual(len(map_frame(state, 29, fps).video_clips), 1)
        self.assertEqual(map_frame(state, 30, fps).video_clips, ())
        self.assertEqual(map_frame(state, 29, fps).video_clips[0].source_ms, 968)

    def test_source_time_does_not_exceed_out_point(self):
        state = self.state(
            [self.clip("a", 0, 520, in_ms=0, out_ms=1000, speed=2.0)]
        )
        for frame in range(0, 32):
            result = map_frame(state, frame, 60)
            if not result.video_clips:
                continue
            mapping = result.video_clips[0]
            self.assertLess(mapping.source_ms, mapping.out_point_ms)
        self.assertTrue(
            any("clamped" in warning for warning in map_frame(state, 31, 60).warnings)
        )

    def test_effect_fields_invalidate_cache(self):
        fields = (
            {"text_style": {"text": "Hello"}},
            {"grade": {"brightness": 0.5}},
            {"chroma": {"enabled": True}},
            {"pos_x": 25},
            {"pos_y": 40},
        )
        baseline = timeline_revision(self.state([self.clip("a", 0, 1000)]))
        for extra in fields:
            changed = timeline_revision(self.state([self.clip("a", 0, 1000, **extra)]))
            self.assertNotEqual(baseline, changed, extra)

    def test_track_type_changes_cache_key(self):
        state = self.state([self.clip("a", 0, 1000, track=1)])
        video_key = frame_cache_key(state, 0, 30, track_types={1: "video"})
        audio_key = frame_cache_key(state, 0, 30, track_types={1: "audio"})
        self.assertNotEqual(video_key, audio_key)
        mapping = map_frame(state, 0, 30, track_types={1: "audio"})
        self.assertEqual(len(mapping.audio_clips), 1)
        self.assertEqual(mapping.video_clips, ())

    def test_global_effect_defaults_apply_to_clips(self):
        data = self.clip("a", 0, 500, out_ms=1000)
        data.pop("speed")
        state = self.state([data])
        clips, warnings = normalize_preview_clips(
            state,
            30,
            defaults={
                "grade": {"brightness": 0.5},
                "chroma": {"enabled": True},
                "text_style": {"text": "Hi"},
                "volume": 0.5,
                "speed": 2.0,
            },
        )
        self.assertEqual(warnings, [])
        self.assertEqual(clips[0]["grade"], {"brightness": 0.5})
        self.assertTrue(clips[0]["chroma"]["enabled"])
        self.assertEqual(clips[0]["text_style"]["text"], "Hi")
        self.assertEqual(clips[0]["volume"], 0.5)
        self.assertEqual(clips[0]["speed"], 2.0)

    def test_clip_effects_override_global_defaults(self):
        state = self.state(
            [
                self.clip(
                    "a",
                    0,
                    1000,
                    grade={"brightness": 0.1},
                    volume=0.9,
                )
            ]
        )
        clips, _ = normalize_preview_clips(
            state,
            30,
            defaults={"grade": {"brightness": 0.5}, "volume": 0.5},
        )
        self.assertEqual(clips[0]["grade"], {"brightness": 0.1})
        self.assertEqual(clips[0]["volume"], 0.9)

    def test_effect_defaults_invalidate_cache(self):
        state = self.state([self.clip("a", 0, 1000)])
        defaults = {"grade": {"brightness": 0.5}}
        self.assertNotEqual(
            timeline_revision(state), timeline_revision(state, defaults=defaults)
        )
        self.assertNotEqual(
            frame_cache_key(state, 0, 30),
            frame_cache_key(state, 0, 30, defaults=defaults),
        )

    def test_empty_timeline(self):
        state = self.state([])
        result = map_frame(state, 0, 30)
        self.assertEqual(result.video_clips, ())
        self.assertEqual(result.audio_clips, ())
        self.assertEqual(result.transitions, ())
        self.assertIsNone(result.gap)
        self.assertEqual(timeline_gaps(state, 30), ())
        self.assertEqual(result.cache_key, frame_cache_key(state, 0, 30))

    def test_multiple_video_tracks_with_different_gaps(self):
        state = self.state(
            [
                self.clip("v1", 0, 1000, track=0),
                self.clip("v2", 2000, 1000, track=1),
                self.clip("a1", 0, 3000, track=2),
            ]
        )
        tracks = {2: "audio"}
        gaps = timeline_gaps(state, 30, tracks)
        self.assertEqual([(gap.start_ms, gap.end_ms) for gap in gaps], [(1000, 2000)])
        result = map_frame(state, 45, 30, track_types=tracks)
        self.assertEqual(result.video_clips, ())
        self.assertEqual(len(result.audio_clips), 1)
        self.assertIsNotNone(result.gap)

    def test_transition_duration_exceeding_overlap(self):
        clips = [self.clip("a", 0, 1000), self.clip("b", 600, 1000)]
        transition = {
            "kind": "crossfade",
            "duration_ms": 800,
            "from_id": "a",
            "to_id": "b",
            "track_index": 0,
        }
        state = self.state(clips, [transition])
        result = map_frame(state, frame_from_ms(800, 30), 30)
        self.assertEqual(len(result.transitions), 1)
        self.assertEqual(result.transitions[0].duration_ms, 400)
        self.assertAlmostEqual(result.transitions[0].progress, 0.5)
        self.assertTrue(any("clamped to overlap" in warning for warning in result.warnings))

    def test_extreme_supported_speeds(self):
        slow = self.state(
            [self.clip("slow", 0, 4000, in_ms=0, out_ms=1000, speed=0.25)]
        )
        slow_result = map_frame(slow, 60, 30)
        self.assertEqual(slow_result.video_clips[0].speed, 0.25)
        self.assertEqual(slow_result.video_clips[0].source_ms, 500)

        fast = self.state(
            [self.clip("fast", 0, 250, in_ms=0, out_ms=1000, speed=4.0)]
        )
        fast_result = map_frame(fast, 7, 30)
        self.assertEqual(fast_result.video_clips[0].speed, 4.0)
        self.assertEqual(fast_result.video_clips[0].source_ms, 932)
        self.assertEqual(map_frame(fast, 8, 30).video_clips, ())

    def test_hidden_state_changes_render_cache_key(self):
        clip = self.clip("v", 0, 1000, track=0)
        visible = self.state([clip])
        hidden = self.state([clip], hidden=(0,))
        self.assertNotEqual(
            frame_cache_key(visible, 0, 30), frame_cache_key(hidden, 0, 30)
        )
        self.assertFalse(map_frame(visible, 0, 30).video_clips[0].hidden)
        self.assertEqual(map_frame(hidden, 0, 30).video_clips, ())


if __name__ == "__main__":
    unittest.main()
