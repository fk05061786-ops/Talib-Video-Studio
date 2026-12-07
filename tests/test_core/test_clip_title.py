"""C2 core tests: per-clip title precedence in ``normalize_clips``.

A clip's own title (``text_overlay`` / ``text_style``) wins over the
global export text (``defaults['text_style']``); clips without a title
fall back to the global text, so existing projects render unchanged.
"""

import tempfile
import unittest
from pathlib import Path

from src.core.sequence_renderer import normalize_clips


def _style_text(style):
    if isinstance(style, dict):
        return style.get("text")
    return getattr(style, "text", None)


class TestClipTitlePrecedence(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.media_a = Path(self._tmp.name) / "a.mp4"
        self.media_b = Path(self._tmp.name) / "b.mp4"
        self.media_a.write_bytes(b"")
        self.media_b.write_bytes(b"")

    def tearDown(self):
        self._tmp.cleanup()

    def _clip(self, clip_id, path, start, **extra):
        data = {
            "id": clip_id,
            "path": str(path),
            "track_index": 0,
            "start": start,
            "duration": 2000,
            "in_point_ms": 0,
            "out_point_ms": 2000,
            "speed": 1.0,
        }
        data.update(extra)
        return data

    def test_overlay_title_beats_global_text(self):
        clips = [
            self._clip("a", self.media_a, 0, text_overlay="ONE"),
            self._clip("b", self.media_b, 2000),
        ]
        usable, warnings = normalize_clips(
            clips, defaults={"text_style": {"text": "GLOBAL"}}
        )
        self.assertEqual(warnings, [])
        by_id = {clip.id: clip for clip in usable}
        self.assertEqual(_style_text(by_id["a"].text_style), "ONE")
        self.assertEqual(_style_text(by_id["b"].text_style), "GLOBAL")

    def test_explicit_text_style_beats_overlay_and_global(self):
        clips = [
            self._clip(
                "a",
                self.media_a,
                0,
                text_overlay="ONE",
                text_style={"text": "TWO"},
            )
        ]
        usable, _warnings = normalize_clips(
            clips, defaults={"text_style": {"text": "GLOBAL"}}
        )
        self.assertEqual(_style_text(usable[0].text_style), "TWO")

    def test_no_title_no_global_means_no_text(self):
        clips = [self._clip("a", self.media_a, 0)]
        usable, _warnings = normalize_clips(clips)
        self.assertIsNone(usable[0].text_style)


if __name__ == "__main__":
    unittest.main()
