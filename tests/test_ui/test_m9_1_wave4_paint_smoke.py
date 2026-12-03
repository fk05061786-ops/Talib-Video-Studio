"""M9.1 wave 4: offscreen paint smoke for aspect-correct timeline thumbnails.

These require PySide6 and run against an offscreen Qt platform. They are
skipped automatically when PySide6 is missing.
"""

import os
import unittest

try:
    from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestThumbnailPaint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_clip_paints_thumbnail_band(self):
        from src.ui.panels.timeline import VisualClipItem

        item = VisualClipItem({"id": "c", "name": "a.mp4", "duration": 4000})
        pixmap = QPixmap(96, 54)
        pixmap.fill(QColor("#2255aa"))
        item.set_thumbnails([pixmap, pixmap, pixmap, pixmap])
        image = QImage(int(item.w) + 2, int(item.h) + 2, QImage.Format_ARGB32)
        image.fill(QColor("#000000"))
        painter = QPainter(image)
        item.paint(painter, None, None)
        painter.end()
        self.assertFalse(image.isNull())
        # Inside the filmstrip band the thumbnail colour covers the body.
        self.assertEqual(QColor(image.pixel(10, 40)), QColor("#2255aa"))

    def test_clip_paints_without_thumbnails(self):
        from src.ui.panels.timeline import VisualClipItem

        item = VisualClipItem({"id": "c", "name": "a.mp4", "duration": 4000})
        image = QImage(int(item.w) + 2, int(item.h) + 2, QImage.Format_ARGB32)
        image.fill(QColor("#000000"))
        painter = QPainter(image)
        item.paint(painter, None, None)
        painter.end()
        self.assertFalse(image.isNull())


if __name__ == "__main__":
    unittest.main()
