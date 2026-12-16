"""Media Bin drag-to-timeline mime contract.

Dragging a bin clip onto the timeline used to do nothing: the drag was
initiated by the plain QListWidget, whose default mime carries only
the item's UserRole clip id, and MediaBinPanel.startDrag (which built
the correct file mime) was never called by Qt's drag initiation.
The timeline drop handler accepts file URLs / application/x-talib-clip,
so the list now emits those formats from its own mimeData().
"""

import os
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QListWidgetItem

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestMediaBinDragMime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.app.project import MediaClip
        from src.ui.panels.media_bin import MediaBinPanel

        self.tmp = Path(tempfile.mkdtemp(prefix="mediabin_drag_"))
        self.panel = MediaBinPanel()
        self.panel.resize(320, 480)
        self.panel.show()
        self._MediaClip = MediaClip

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _clip(self, path: Path, clip_id: str = "c1") -> object:
        return self._MediaClip(
            id=clip_id,
            name=path.name,
            path=path,
            duration=1.0,
            resolution="160x120",
            fps=10.0,
            format="mp4",
            size=path.stat().st_size if path.exists() else 0,
            imported_at=datetime.now(),
        )

    def test_drag_mime_carries_file_url_and_talib_format(self):
        clip_path = self.tmp / "clip_one.mp4"
        clip_path.write_bytes(b"fake")
        clip = self._clip(clip_path)
        self.panel.set_clips([clip])

        lst = self.panel._clip_list
        index = lst.model().index(0, 0)
        mime = lst.mimeData([index])

        expected = clip_path.resolve()
        self.assertTrue(mime.hasUrls(), "drag mime must carry file URLs")
        self.assertEqual(
            [Path(u.toLocalFile()) for u in mime.urls()], [expected]
        )
        self.assertTrue(mime.hasFormat("application/x-talib-clip"))
        self.assertEqual(
            Path(bytes(mime.data("application/x-talib-clip")).decode("utf-8")),
            expected,
        )

    def test_selected_indexes_drag_contract(self):
        clip_path = self.tmp / "clip_two.mp4"
        clip_path.write_bytes(b"fake")
        self.panel.set_clips([self._clip(clip_path)])
        lst = self.panel._clip_list
        lst.setCurrentRow(0)
        mime = lst.mimeData(lst.selectedIndexes())
        self.assertTrue(mime.hasUrls())
        self.assertEqual(
            Path(mime.urls()[0].toLocalFile()), clip_path.resolve()
        )

    def test_drag_mime_with_item_list(self):
        # Qt's own drag initiation calls mimeData with QListWidgetItems.
        clip_path = self.tmp / "clip_items.mp4"
        clip_path.write_bytes(b"fake")
        self.panel.set_clips([self._clip(clip_path)])
        lst = self.panel._clip_list
        mime = lst.mimeData([lst.item(0)])
        self.assertTrue(mime.hasUrls())
        self.assertEqual(
            Path(mime.urls()[0].toLocalFile()), clip_path.resolve()
        )

    def test_unknown_clip_id_falls_back_without_urls(self):
        item = QListWidgetItem("ghost (mp4)")
        item.setData(Qt.UserRole, "no-such-clip")
        item.setFlags(item.flags() | Qt.ItemIsDragEnabled)
        self.panel._clip_list.addItem(item)
        lst = self.panel._clip_list
        mime = lst.mimeData([lst.model().index(0, 0)])
        self.assertFalse(mime.hasUrls())


if __name__ == "__main__":
    unittest.main()
