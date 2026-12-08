"""App icon + Windows version resource tests (Verify 4).

The EXE icon/version come from ``talib_video_studio.spec`` referencing
``src/ui/assets/app.ico`` and ``version_info.txt``. These tests pin the
wiring (files exist, spec references them, Qt can load the icon) so
rebuilding the EXE cannot silently lose them again.
"""

import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ICON = ROOT / "src" / "ui" / "assets" / "app.ico"
SPEC = ROOT / "talib_video_studio.spec"
VERSION_FILE = ROOT / "version_info.txt"


class TestIconAndVersionWiring(unittest.TestCase):
    def test_icon_file_exists_and_is_ico(self):
        self.assertTrue(ICON.is_file(), f"missing icon: {ICON}")
        data = ICON.read_bytes()
        self.assertGreater(len(data), 1000)
        # ICONDIR header: reserved(0) + type 1 (icon)
        self.assertEqual(data[2:4], b"\x01\x00")

    def test_spec_references_icon_and_version(self):
        text = SPEC.read_text(encoding="utf-8")
        self.assertIn("app.ico", text)
        self.assertIn("version_info.txt", text)
        self.assertNotIn("icon=None", text)

    def test_version_info_declares_quad_matching_package_version(self):
        from src import __version__

        text = VERSION_FILE.read_text(encoding="utf-8")
        self.assertIn("VSVersionInfo(", text)
        major = __version__.split(".")[0]
        self.assertIn(f"filevers=({major},", text)
        self.assertIn("TalibVideoStudio.exe", text)


try:
    from PySide6.QtGui import QIcon, QImageReader
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
    HAS_ICO = b"ico" in QImageReader.supportedImageFormats()
except Exception:
    HAS_QT = False
    HAS_ICO = False


@unittest.skipUnless(HAS_QT and HAS_ICO, "Qt ico image plugin unavailable")
class TestIconLoadsInQt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_qicon_has_pixmaps(self):
        icon = QIcon(str(ICON))
        self.assertFalse(icon.isNull())
        sizes = {(s.width(), s.height()) for s in icon.availableSizes()}
        self.assertIn((32, 32), sizes)
        self.assertFalse(icon.pixmap(32, 32).isNull())


if __name__ == "__main__":
    unittest.main()
