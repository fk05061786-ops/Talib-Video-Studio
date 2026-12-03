"""M9.1: dragLeaveEvent consumption silences the GraphicsView warning.

These require PySide6 and run against an offscreen Qt platform. They are
skipped automatically when PySide6 is missing.
"""

import os
import unittest

try:
    from PySide6.QtGui import QDragLeaveEvent
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestDragLeaveConsumed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_drag_leave_is_accepted_without_enter(self):
        from src.ui.panels.timeline import TimelinePanel

        panel = TimelinePanel()
        try:
            event = QDragLeaveEvent()
            panel.view.dragLeaveEvent(event)
            self.assertTrue(event.isAccepted())
        finally:
            panel.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
