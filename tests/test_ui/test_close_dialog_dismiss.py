"""Close-responsiveness tests: a visible modal dialog (e.g. the
"Export Complete" QMessageBox shown after an export) must not swallow
the user's quit request. Closing the main window first dismisses
visible top-level dialogs, then proceeds with the normal close path.
"""

import os
import unittest

try:
    from PySide6.QtGui import QCloseEvent
    from PySide6.QtWidgets import QApplication, QDialog

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestCloseDismissesDialogs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.main_window import MainWindow

        self.window = MainWindow(config={})
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window._dirty = False
        self.window.close()
        self.app.processEvents()

    def _show_dialog(self):
        dialog = QDialog(self.window)
        dialog.setWindowTitle("Export Complete")
        dialog.show()
        self.app.processEvents()
        return dialog

    def test_visible_dialog_is_dismissed(self):
        dialog = self._show_dialog()
        self.assertTrue(dialog.isVisible())
        closed = self.window._dismiss_visible_dialogs()
        self.app.processEvents()
        self.assertGreaterEqual(closed, 1)
        self.assertFalse(dialog.isVisible())

    def test_close_event_dismisses_dialog_and_accepts(self):
        dialog = self._show_dialog()
        self.window._dirty = False
        event = QCloseEvent()
        self.window.closeEvent(event)
        self.app.processEvents()
        self.assertTrue(event.isAccepted())
        self.assertFalse(dialog.isVisible())

    def test_no_dialogs_is_a_noop(self):
        dialog = self._show_dialog()
        dialog.close()
        self.app.processEvents()
        self.assertEqual(self.window._dismiss_visible_dialogs(), 0)


if __name__ == "__main__":
    unittest.main()
