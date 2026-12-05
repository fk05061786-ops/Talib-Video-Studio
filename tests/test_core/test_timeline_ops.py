"""Headless tests for timeline edit geometry and core overlap rules."""

import unittest

from src.core.timeline import TimelineManager
from src.core.timeline_ops import (
    clamp,
    clip_edges,
    duplicate_clips,
    move_clips,
    ms_from_x,
    roll_edit,
    slip_edit,
    slide_edit,
    overlapping_clip,
    razor_segments,
    resolve_move,
    resolve_trim,
    ripple_delete_plan,
    apply_ripple_plan,
    ripple_shift,
    trim_clip,
    snap_position,
    track_from_y,
    trim_bounds,
)


class TestTimelineGeometry(unittest.TestCase):
    def test_clamp_and_coordinates(self):
        self.assertEqual(clamp(-5, 0, 10), 0)
        self.assertEqual(clamp(15, 0, 10), 10)
        self.assertEqual(ms_from_x(500, 0.1), 5000)
        self.assertEqual(ms_from_x(10, 0), 0)
        self.assertEqual(track_from_y(5, 4), 0)
        self.assertEqual(track_from_y(85, 4), 1)
        self.assertEqual(track_from_y(9999, 4), 3)

    def test_snap_position(self):
        self.assertEqual(snap_position(103, [0, 100, 200], 10), 100)
        self.assertEqual(snap_position(105, [0, 200], 10), 105)
        self.assertEqual(snap_position(50, [0, 100], 0), 50)

    def test_clip_edges_and_overlap(self):
        clips = [
            {"id": "a", "start": 0, "duration": 1000, "track_index": 0},
            {"id": "b", "start": 2000, "duration": 1000, "track_index": 0},
        ]
        self.assertEqual(clip_edges(clips), [0, 1000, 2000, 3000])
        self.assertEqual(overlapping_clip(clips, 1500, 2500, track_index=0), "b")
        self.assertIsNone(overlapping_clip(clips, 1000, 2000, track_index=0))
        self.assertIsNone(overlapping_clip(clips, 2000, 3000, ignore_id="b", track_index=0))

    def test_resolve_move(self):
        clips = [{"id": "a", "start": 2000, "duration": 1000, "track_index": 0}]
        self.assertEqual(
            resolve_move(1000, 1000, 0, clips, [1000], 50), 1000
        )
        self.assertIsNone(
            resolve_move(1500, 1000, 0, clips, [1500], 50)
        )
        self.assertEqual(
            resolve_move(1500, 1000, 1, clips, [], 0), 1500
        )

    def test_trim_bounds(self):
        self.assertEqual(trim_bounds(1000, 2000, "start", 500), (1500, 1500))
        self.assertEqual(trim_bounds(1000, 2000, "end", -500), (1000, 1500))
        self.assertEqual(trim_bounds(0, 100, "start", -500), (0, 100))

    def test_resolve_trim_rejects_overlap(self):
        clips = [{"id": "b", "start": 3000, "duration": 1000, "track_index": 0}]
        self.assertIsNone(
            resolve_trim(0, 1000, "end", 3000, 0, clips, [], 0, ignore_id="a")
        )
        self.assertEqual(
            resolve_trim(0, 1000, "end", 1000, 0, clips, [], 0, ignore_id="a"),
            (0, 2000),
        )

    def test_ripple_shift(self):
        clips = [
            {"id": "a", "start": 0, "duration": 1000, "track_index": 0},
            {"id": "b", "start": 1000, "duration": 1000, "track_index": 0},
            {"id": "c", "start": 2000, "duration": 1000, "track_index": 0},
        ]
        self.assertEqual(
            ripple_shift(clips, 1000, 500, ("a",)),
            [("b", 1500), ("c", 2500)],
        )
        self.assertEqual(ripple_shift(clips, 1000, 0), [])

    def test_razor_segments(self):
        segments = razor_segments(0, 5000, 2000, 0, 5000)
        self.assertEqual(
            segments, [(0, 2000, 0, 2000), (2000, 3000, 2000, 5000)]
        )
        self.assertEqual(razor_segments(0, 5000, 0), [])
        self.assertEqual(razor_segments(0, 5000, 5000), [])


class TestProfessionalEditHelpers(unittest.TestCase):
    def clip(self, clip_id, start, duration, track=0, speed=1.0, effects=None):
        data = {
            "id": clip_id,
            "start": start,
            "duration": duration,
            "track_index": track,
            "in_point_ms": 0,
            "out_point_ms": int(duration * speed),
            "speed": speed,
            "opacity": 0.8,
            "grade": {"brightness": 0.2},
        }
        if effects:
            data.update(effects)
        return data

    def test_trim_preserves_source_points_and_effects(self):
        clip = self.clip("a", 0, 1000, speed=2.0)
        trimmed = trim_clip(clip, "start", 100, 10)
        self.assertEqual(trimmed["start"], 100)
        self.assertEqual(trimmed["duration"], 900)
        self.assertEqual(trimmed["in_point_ms"], 200)
        self.assertEqual(trimmed["out_point_ms"], 2000)
        self.assertEqual(trimmed["grade"], {"brightness": 0.2})
        self.assertEqual(trimmed["opacity"], 0.8)
        end_trim = trim_clip(clip, "end", -100, 10)
        self.assertEqual(end_trim["out_point_ms"], 1800)

    def test_trim_never_creates_negative_duration(self):
        clip = self.clip("a", 0, 100)
        self.assertEqual(trim_clip(clip, "start", -500, 10)["start"], 0)
        self.assertEqual(trim_clip(clip, "end", -500, 10)["duration"], 100)

    def test_trim_never_extends_past_source_length(self):
        clip = self.clip("a", 0, 1000, effects={"source_duration_ms": 1000})
        extended = trim_clip(clip, "end", 500, 10)
        self.assertEqual(extended["duration"], 1000)
        self.assertEqual(extended["out_point_ms"], 1000)
        shifted = self.clip("b", 2000, 1000, effects={"source_duration_ms": 1000})
        clamped = trim_clip(shifted, "start", -500, 10)
        self.assertEqual(clamped["start"], 2000)
        self.assertEqual(clamped["duration"], 1000)
        self.assertEqual(clamped["in_point_ms"], 0)
        fast = self.clip(
            "c", 0, 1000, speed=2.0, effects={"source_duration_ms": 2000}
        )
        self.assertEqual(trim_clip(fast, "end", 500, 10)["duration"], 1000)

    def test_roll_moves_shared_boundary(self):
        first = self.clip("a", 0, 1000)
        second = self.clip("b", 1000, 1000)
        rolled_a, rolled_b = roll_edit(first, second, 100, 10)
        self.assertEqual(rolled_a["duration"], 1100)
        self.assertEqual(rolled_a["out_point_ms"], 1100)
        self.assertEqual(rolled_b["start"], 1100)
        self.assertEqual(rolled_b["in_point_ms"], 100)
        self.assertEqual(rolled_b["duration"], 900)

    def test_roll_clamps_at_minimum_duration(self):
        first = self.clip("a", 0, 100)
        second = self.clip("b", 100, 100)
        rolled_a, rolled_b = roll_edit(first, second, -500, 10)
        self.assertEqual(rolled_a["duration"], 100)
        self.assertEqual(rolled_b["duration"], 100)

    def test_slip_keeps_timeline_position(self):
        clip = self.clip("a", 500, 1000, speed=1.0)
        slipped = slip_edit(clip, -100, 10)
        self.assertEqual(slipped["start"], 500)
        self.assertEqual(slipped["duration"], 1000)
        self.assertEqual(slipped["in_point_ms"], 0)
        self.assertEqual(slipped["out_point_ms"], 1000)
        forward = slip_edit(clip, 100, 10)
        self.assertEqual(forward["in_point_ms"], 100)
        self.assertEqual(forward["out_point_ms"], 1100)

    def test_slide_moves_neighbours_on_same_track_only(self):
        clip = self.clip("a", 1000, 1000)
        peer = self.clip("b", 2000, 1000)
        other_track = self.clip("c", 2000, 1000, track=1)
        moved, updates = slide_edit(clip, [peer, other_track], 100, 10)
        self.assertEqual(moved["start"], 1100)
        self.assertEqual(dict(updates), {"b": 2100})
        self.assertNotIn("c", dict(updates))

    def test_duplicate_preserves_effects_and_gives_fresh_id(self):
        first = self.clip("a", 0, 1000)
        second = self.clip("b", 1000, 1000)
        copies = duplicate_clips([first, second], ["a"])
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0]["id"], "a_copy")
        self.assertEqual(copies[0]["start"], 1000)
        self.assertEqual(copies[0]["grade"], {"brightness": 0.2})

    def test_multi_move_rejects_collision_and_preserves_effects(self):
        first = self.clip("a", 0, 1000)
        second = self.clip("b", 1000, 1000)
        plan = move_clips([first, second], ["b"], -100, 10)
        self.assertIsNone(plan)
        plan = move_clips([first, second], ["b"], 100, 10)
        self.assertEqual(plan, [("b", 1100, 0)])
        self.assertEqual(second["grade"], {"brightness": 0.2})

    def test_ripple_delete_across_multiple_clips(self):
        first = self.clip("a", 0, 1000)
        second = self.clip("b", 1000, 1000)
        third = self.clip("c", 2000, 1000)
        target, shifts = ripple_delete_plan([first, second, third], "b")
        self.assertIsNotNone(target)
        remaining = apply_ripple_plan([first, second, third], "b", shifts)
        self.assertEqual([c["id"] for c in remaining], ["a", "c"])
        self.assertEqual(remaining[1]["start"], 1000)


class TestCoreOverlapRules(unittest.TestCase):
    def setUp(self):
        self.manager = TimelineManager()

    def test_overlapping_add_rejected(self):
        self.assertIsNotNone(self.manager.add_clip_to_track("c1", "a", 0, 0, 5000))
        self.assertIsNone(self.manager.add_clip_to_track("c2", "b", 0, 2000, 5000))
        self.assertEqual(len(self.manager.tracks[0].items), 1)

    def test_overlap_allowed_when_requested(self):
        manager = TimelineManager(allow_overlap=True)
        manager.add_clip_to_track("c1", "a", 0, 0, 5000)
        self.assertIsNotNone(manager.add_clip_to_track("c2", "b", 0, 2000, 5000))

    def test_move_into_occupied_track_rejected(self):
        first = self.manager.add_clip_to_track("c1", "a", 0, 0, 5000)
        self.manager.add_clip_to_track("c2", "b", 1, 1000, 2000)
        self.assertFalse(self.manager.move_item(first.id, 1, 1500))
        self.assertTrue(self.manager.move_item(first.id, 1, 4000))

    def test_trim_into_neighbour_rejected(self):
        first = self.manager.add_clip_to_track("c1", "a", 0, 0, 1000)
        self.manager.add_clip_to_track("c2", "b", 0, 3000, 1000)
        self.assertFalse(self.manager.trim_item(first.id, 0, 3500))
        self.assertTrue(self.manager.trim_item(first.id, 0, 2000))

    def test_locked_tracks_still_block(self):
        self.manager.tracks[0].is_locked = True
        self.assertIsNone(self.manager.add_clip_to_track("c1", "a", 0, 0, 1000))


if __name__ == "__main__":
    unittest.main()
