"""R4: ``src.core.media`` must be importable without PySide6.

The non-thumbnail helpers (``get_media_info``, ``get_media_duration``,
``extract_frame``) only need ffprobe/ffmpeg subprocesses. Qt must be
imported lazily inside ``get_clip_thumbnail`` — the single GUI-bound
helper — so headless/core consumers never pull in PySide6.
"""

import subprocess
import sys
import unittest

_BLOCK_QT_SNIPPET = """
import sys

class _Blocker:
    def find_spec(self, name, path=None, target=None):
        if name == "PySide6" or name.startswith("PySide6."):
            raise ImportError("PySide6 blocked by test")
        return None

sys.meta_path.insert(0, _Blocker())
import src.core.media as media

info = media.get_media_info("definitely_missing_file.mp4")
assert info["duration"] == 0.0, info
assert callable(media.get_media_duration)
assert callable(media.extract_frame)
assert callable(media.get_clip_thumbnail)
assert "PySide6" not in sys.modules
print("MEDIA_IMPORT_OK_WITHOUT_QT")
"""


class TestMediaImportWithoutQt(unittest.TestCase):
    def test_media_module_imports_without_pyside6(self):
        result = subprocess.run(
            [sys.executable, "-c", _BLOCK_QT_SNIPPET],
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"stdout={result.stdout!r}\nstderr={result.stderr!r}",
        )
        self.assertIn("MEDIA_IMPORT_OK_WITHOUT_QT", result.stdout)


_THUMBNAIL_SNIPPET = """
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import sys
from PySide6.QtWidgets import QApplication

app = QApplication(sys.argv)
from src.core.media import get_clip_thumbnail

# Cache-miss path: missing file must yield a solid fallback pixmap,
# not raise (regression: fill(QImage.Format_RGB32) raised TypeError).
pixmap = get_clip_thumbnail("definitely_missing_file.mp4", 160, 90)
assert not pixmap.isNull(), "fallback pixmap is null"
assert (pixmap.width(), pixmap.height()) == (160, 90), pixmap.size()
print("THUMBNAIL_FALLBACK_OK")
"""


class TestClipThumbnailFallback(unittest.TestCase):
    def test_missing_file_returns_fallback_pixmap(self):
        env = dict(**__import__("os").environ)
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
        result = subprocess.run(
            [sys.executable, "-c", _THUMBNAIL_SNIPPET],
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"stdout={result.stdout!r}\nstderr={result.stderr!r}",
        )
        self.assertIn("THUMBNAIL_FALLBACK_OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
