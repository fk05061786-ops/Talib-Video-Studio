"""Trim dirty-mark + Clear Trim tests (Cleanup 3).

Setting or clearing the program-monitor export range (Set In/Set Out /
Clear Trim) is a project change: it must mark the project dirty so
closing prompts to save, and the panel settings must mirror the range
immediately (keys removed again on clear). Project restore through
``set_trim_range`` must NOT mark dirty or emit.
"""

import os
import unittest

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestPlayerTrimSignal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.player import VideoPlayerWidget

        self.player = VideoPlayerWidget()
        self.emitted = []
        self.player.trim_changed.connect(
            lambda i, o: self.emitted.append((i, o))
        )

    def tearDown(self):
        self.player.deleteLater()
        self.app.processEvents()

    def test_set_in_out_emits_and_enables_clear(self):
        self.assertFalse(self.player._clear_trim_btn.isEnabled())
        self.player.set_trim_in(1000)
        self.player.set_trim_out(3000)
        self.assertEqual(self.emitted, [(1000, 0), (1000, 3000)])
        self.assertTrue(self.player._clear_trim_btn.isEnabled())
        self.assertIn("Trim:", self.player._trim_status.text())

    def test_clear_trim_resets_emits_and_disables(self):
        self.player.set_trim_in(1000)
        self.player.set_trim_out(3000)
        self.emitted.clear()
        self.player.clear_trim()
        self.assertEqual(self.player.get_trim_range(), (0, 0))
        self.assertEqual(self.emitted, [(0, 0)])
        self.assertEqual(self.player._trim_status.text(), "No trim")
        self.assertFalse(self.player._clear_trim_btn.isEnabled())

    def test_clear_button_click_clears_trim(self):
        self.player.set_trim_in(500)
        self.player.set_trim_out(1500)
        self.player._clear_trim_btn.click()
        self.app.processEvents()
        self.assertEqual(self.player.get_trim_range(), (0, 0))

    def test_restore_range_does_not_emit(self):
        self.player.set_trim_range(1000, 3000)
        self.assertEqual(self.emitted, [])
        self.assertEqual(self.player.get_trim_range(), (1000, 3000))
        self.assertTrue(self.player._clear_trim_btn.isEnabled())


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestTrimDirtyWiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.main_window import MainWindow

        self.window = MainWindow(config={})
        self.window.show()
        self.app.processEvents()
        self.player = self.window._video_player
        self.panel_settings = self.window._export_panel._current_settings

    def tearDown(self):
        self.window._dirty = False
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_set_trim_marks_dirty_and_syncs_settings(self):
        self.assertFalse(self.window._dirty)
        self.player.set_trim_in(1000)
        self.assertTrue(self.window._dirty)
        self.player.set_trim_out(3000)
        self.assertEqual(self.panel_settings.get("range_in_ms"), 1000)
        self.assertEqual(self.panel_settings.get("range_out_ms"), 3000)

    def test_clear_trim_marks_dirty_and_removes_keys(self):
        self.player.set_trim_in(1000)
        self.player.set_trim_out(3000)
        self.window._dirty = False
        self.player.clear_trim()
        self.assertTrue(self.window._dirty)
        self.assertNotIn("range_in_ms", self.panel_settings)
        self.assertNotIn("range_out_ms", self.panel_settings)
        document = self.window._build_document()
        self.assertNotIn("range_in_ms", document.export_settings)

    def test_restore_does_not_mark_dirty(self):
        self.window._sync_trim_from_settings(
            {"range_in_ms": 1000, "range_out_ms": 3000}
        )
        self.assertFalse(self.window._dirty)
        self.assertEqual(self.player.get_trim_range(), (1000, 3000))


if __name__ == "__main__":
    unittest.main()
