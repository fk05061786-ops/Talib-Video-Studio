"""Tests for the bounded preview frame cache."""

import unittest

from src.core.preview_cache import (
    PreviewFrameCache,
    preview_frame_key,
)


class TestPreviewFrameCache(unittest.TestCase):
    def test_hit_and_miss(self):
        cache = PreviewFrameCache(1024)
        key = preview_frame_key("rev1", 0, 16, 16)
        self.assertIsNone(cache.get(key))
        self.assertTrue(cache.put(key, b"a" * 16, 16, 16, "rev1", 0))
        hit = cache.get(key)
        self.assertIsNotNone(hit)
        self.assertEqual(hit.data, b"a" * 16)
        stats = cache.stats()
        self.assertEqual(stats["hits"], 1)
        self.assertEqual(stats["misses"], 1)
        self.assertEqual(stats["bytes"], 16)

    def test_lru_eviction(self):
        cache = PreviewFrameCache(40)
        keys = [
            preview_frame_key("rev1", frame, 2, 2)
            for frame in range(4)
        ]
        for index, key in enumerate(keys[:3]):
            cache.put(key, bytes([index]) * 12, 2, 2, "rev1", index)
        cache.get(keys[1])
        cache.put(keys[3], b"\x03" * 12, 2, 2, "rev1", 3)
        self.assertIsNone(cache.get(keys[0]))
        self.assertIsNotNone(cache.get(keys[1]))
        self.assertIsNotNone(cache.get(keys[2]))
        self.assertIsNotNone(cache.get(keys[3]))
        self.assertLessEqual(cache.used_bytes, 40)

    def test_budget_is_hard_limit(self):
        cache = PreviewFrameCache(20)
        self.assertFalse(
            cache.put("big", b"x" * 21, 21, 1)
        )
        self.assertEqual(cache.count, 0)
        self.assertEqual(cache.used_bytes, 0)
        cache.put("a", b"x" * 10, 10, 1)
        cache.put("b", b"y" * 10, 10, 1)
        self.assertEqual(cache.count, 2)
        cache.put("c", b"z" * 10, 10, 1)
        self.assertLessEqual(cache.used_bytes, 20)

    def test_revision_invalidation(self):
        cache = PreviewFrameCache(1024)
        old = preview_frame_key("old", 0, 4, 4)
        new = preview_frame_key("new", 0, 4, 4)
        cache.put(old, b"o" * 48, 4, 4, "old", 0)
        cache.put(new, b"n" * 48, 4, 4, "new", 0)
        self.assertEqual(cache.invalidate_revision("old"), 1)
        self.assertIsNone(cache.get(old))
        self.assertIsNotNone(cache.get(new))
        self.assertEqual(cache.used_bytes, 48)

    def test_resolution_and_extra_state_are_distinct(self):
        full = preview_frame_key("rev", 5, 1920, 1080, "full")
        half = preview_frame_key("rev", 5, 960, 540, "half")
        extra = preview_frame_key(
            "rev", 5, 1920, 1080, "full", {"track_types": {1: "audio"}}
        )
        self.assertEqual(len({full, half, extra}), 3)

    def test_clear(self):
        cache = PreviewFrameCache(1024)
        cache.put("a", b"a" * 12, 2, 2, "rev", 0)
        cache.clear()
        self.assertEqual(cache.count, 0)
        self.assertEqual(cache.used_bytes, 0)
        self.assertIsNone(cache.get("a"))


if __name__ == "__main__":
    unittest.main()
