"""Step 5: ClipPropertiesDialog fields for found / missing clips."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


def _clip_dict(path, **overrides):
    values = {
        "id": "x1",
        "name": Path(path).name,
        "path": str(path),
        "duration": 12.5,
        "resolution": "1920x1080",
        "fps": 30.0,
        "format": "mp4",
        "size": 4 * 1024 * 1024,
        "imported_at": "2026-01-03T12:00:00",
        "display_name": "",
        "bin_id": None,
    }
    values.update(overrides)
    return values


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestClipPropertiesDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="clip_props_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_found_clip_fields(self):
        from src.ui.dialogs import ClipPropertiesDialog

        path = self.tmp / "beach.mp4"
        path.write_bytes(b"x")
        proxy = self.tmp / "proxies" / "beach_proxy.mp4"
        dialog = ClipPropertiesDialog(
            _clip_dict(path, display_name="Sunset"), proxy
        )
        self.assertEqual(dialog.path_label.text(), str(path))
        self.assertEqual(dialog.status_label.text(), "Found")
        self.assertIn("12.50s", dialog._duration_label.text())
        self.assertIn("Sunset", dialog._display_label.text())
        self.assertEqual(dialog._proxy_label.text(), str(proxy))
        dialog.close()

    def test_missing_clip_fields(self):
        from src.ui.dialogs import ClipPropertiesDialog

        path = self.tmp / "gone.mp4"
        dialog = ClipPropertiesDialog(_clip_dict(path))
        self.assertIn("Not found", dialog.path_label.text())
        self.assertIn("Missing", dialog.status_label.text())
        self.assertEqual(dialog._proxy_label.text(), "Not generated")
        dialog.close()


if __name__ == "__main__":
    unittest.main()
