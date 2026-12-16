"""Track stacking order tests (multi-track bugfix).

UI track rows: the FIRST header added is V2 (top row, track_index 0),
then V1 (track_index 1). Compositing must therefore draw higher
track_index rows first and track 0 last (on top) — in BOTH the export
sequence renderer and the composed preview.

Regression being pinned: both used to overlay in ascending
track_index order, which put V1 (track 1) on top of V2 (track 0) —
the opposite of what the timeline shows. Data order is intentionally
unchanged (``normalize_*`` still sorts ascending; existing .tvs
projects need no migration — only the render order flipped).
"""

import re
import tempfile
import unittest
from pathlib import Path

from src.core.preview_command import build_composed_preview_command
from src.core.sequence_renderer import build_sequence_command, normalize_clips
from src.core.undo import TimelineState

OVERLAY_RE = re.compile(r"\[([vc])(\d+)\]overlay")


def _clip_dict(clip_id, path, track_index, start=0, **extra):
    data = {
        "id": clip_id,
        "path": str(path),
        "track_index": track_index,
        "start": start,
        "duration": 2000,
        "in_point_ms": 0,
        "out_point_ms": 2000,
        "speed": 1.0,
    }
    data.update(extra)
    return data


class TestTrackStackingOrder(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.media = Path(self._tmp.name) / "clip.mp4"
        self.media.write_bytes(b"")

    def tearDown(self):
        self._tmp.cleanup()

    def _two_track_dicts(self, **top_extra):
        return [
            _clip_dict("v1row", self.media, 1),
            _clip_dict("v2row", self.media, 0, **top_extra),
        ]

    def test_normalize_order_unchanged_ascending(self):
        # Old projects keep their data/order: normalize still lists
        # track 0 first; only the overlay draw order was reversed.
        usable, warnings = normalize_clips(self._two_track_dicts())
        self.assertEqual(warnings, [])
        self.assertEqual([c.track_index for c in usable], [0, 1])

    def test_export_overlay_draws_bottom_row_first(self):
        usable, _ = normalize_clips(self._two_track_dicts())
        command, _duration = build_sequence_command(
            usable, "out.mp4", fps=10, resolution="64x48"
        )
        filt = " ".join(command)
        order = [m.group(2) for m in OVERLAY_RE.finditer(filt)]
        # Input 0 = track 0 (V2 top row), input 1 = track 1 (V1).
        # V1 must be drawn first, V2 last so V2 lands on top.
        self.assertEqual(order, ["1", "0"])

    def test_preview_overlay_draws_bottom_row_first(self):
        state = TimelineState(clips=self._two_track_dicts())
        command = build_composed_preview_command(
            state, 5, 10, "64x48", "full", frame_limit=1
        )
        filt = " ".join(command.argv)
        order = [m.group(2) for m in OVERLAY_RE.finditer(filt)]
        self.assertEqual(order, ["1", "0"])

    def test_title_on_top_row_renders_and_stays_on_top(self):
        usable, _ = normalize_clips(
            self._two_track_dicts(text_overlay="TOPROW")
        )
        command, _duration = build_sequence_command(
            usable, "out.mp4", fps=10, resolution="64x48"
        )
        filt = " ".join(command)
        self.assertIn("drawtext=text='TOPROW'", filt)
        order = [m.group(2) for m in OVERLAY_RE.finditer(filt)]
        self.assertEqual(order, ["1", "0"])


if __name__ == "__main__":
    unittest.main()
