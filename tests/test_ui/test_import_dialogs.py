"""Step 6: multi-file / folder import dialog helpers."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from PySide6.QtWidgets import QApplication, QFileDialog

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestImportDialogs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="import_dialogs_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, rel):
        path = self.tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        return path

    def test_collect_folder_media_sorts_and_filters(self):
        from src.ui.dialogs import _collect_folder_media

        b = self._write("b.mp4")
        a = self._write("a.MOV")
        sub = self._write("sub/c.mkv")
        self._write("notes.txt")
        self._write(".git/hidden.mp4")
        self._write(".secret.mp4")
        self._write("sub/.hiddenfile.avi")

        found = _collect_folder_media(self.tmp)
        self.assertEqual(found, sorted([a, b, sub]))

    def test_show_import_files_dialog_maps_paths(self):
        from src.ui.dialogs import show_import_files_dialog

        with patch.object(
            QFileDialog,
            "getOpenFileNames",
            return_value=(["/x/a.mp4", "/x/b.mov"], "Video Files (*.mp4 *.mov)"),
        ):
            result = show_import_files_dialog(None)
        self.assertEqual(result, [Path("/x/a.mp4"), Path("/x/b.mov")])

    def test_show_import_folder_dialog_cancel_and_collect(self):
        from src.ui.dialogs import show_import_folder_dialog

        with patch.object(QFileDialog, "getExistingDirectory", return_value=""):
            self.assertEqual(show_import_folder_dialog(None), [])

        keep = self._write("keep.mp4")
        self._write("skip.txt")
        with patch.object(
            QFileDialog, "getExistingDirectory", return_value=str(self.tmp)
        ):
            self.assertEqual(show_import_folder_dialog(None), [keep])


if __name__ == "__main__":
    unittest.main()
