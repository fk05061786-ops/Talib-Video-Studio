"""MediaAssetCache disk pruning bounds (oldest entries evicted)."""

import os
import tempfile
import unittest
from pathlib import Path

from src.core.media_cache import CACHE_DIR, MediaAssetCache
from src.utils.packaging import user_data_dir


class TestMediaCachePrune(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mediacache_prune_"))
        self.cache = MediaAssetCache(folder=self.tmp)

    def tearDown(self):
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def _touch(self, path: Path, mtime: float) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        os.utime(path, (mtime, mtime))

    def test_prune_removes_oldest_beyond_bounds(self):
        base = 1_700_000_000.0
        for i in range(3):
            thumb = self.tmp / "thumbs" / f"key{i}" / "00.jpg"
            self._touch(thumb, base + i * 10)
            wave = self.tmp / "waveforms" / f"w{i}.json"
            self._touch(wave, base + i * 10)
        # Directory mtimes follow their contents on most filesystems;
        # set them explicitly so ordering is deterministic.
        for i in range(3):
            os.utime(self.tmp / "thumbs" / f"key{i}", (base + i * 10,) * 2)

        removed = self.cache.prune(max_thumbs=2, max_waveforms=1)

        self.assertEqual(removed, 3)  # 1 thumb dir + 2 waveform files
        self.assertFalse((self.tmp / "thumbs" / "key0").exists())
        self.assertTrue((self.tmp / "thumbs" / "key2").exists())
        self.assertFalse((self.tmp / "waveforms" / "w0.json").exists())
        self.assertTrue((self.tmp / "waveforms" / "w2.json").exists())

    def test_default_cache_dir_is_user_data_dir_not_install_dir(self):
        # Default cache must be per-user writable (%LOCALAPPDATA%\
        # TalibVideoStudio\cache), never inside the EXE install folder.
        self.assertEqual(CACHE_DIR, user_data_dir() / "cache")
        self.assertEqual(CACHE_DIR.name, "cache")
        self.assertEqual(CACHE_DIR.parent.name, "TalibVideoStudio")

    def test_prune_noop_when_within_bounds(self):
        self._touch(self.tmp / "waveforms" / "w0.json", 1_700_000_000.0)
        self.assertEqual(self.cache.prune(max_thumbs=2, max_waveforms=5), 0)
        self.assertTrue((self.tmp / "waveforms" / "w0.json").exists())


if __name__ == "__main__":
    unittest.main()
