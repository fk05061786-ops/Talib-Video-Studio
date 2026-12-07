"""C1 reopen-persistence tests: Set In/Set Out must survive save/reopen.

Regression: setting the trim and saving (Ctrl+S) without any preview
refresh or export in between used to lose the range, because only the
export provider mirrored the live trim into the panel settings that
``_build_document`` serializes. On load, the saved range must also be
restored into the program monitor (and reset when absent, so it never
leaks from a previous project).
"""

import os
import unittest
from types import SimpleNamespace

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestC1ReopenPersistence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.main_window import MainWindow

        self.window = MainWindow(config={})
        self.window.show()
        self.app.processEvents()

        def snapshot():
            return SimpleNamespace(
                clips=[
                    {
                        "id": "v1",
                        "path": "clip.mp4",
                        "start": 0,
                        "duration": 10000,
                    }
                ],
                transitions=[],
                muted_tracks=[],
                solo_tracks=[],
            )

        self.window._timeline_panel.snapshot = snapshot

    def tearDown(self):
        self.window._dirty = False
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_build_document_includes_live_trim_without_provider(self):
        player = self.window._video_player
        player.set_trim_in(2167)
        player.set_trim_out(4200)
        # Deliberately do NOT call _sequence_export_data(): a plain
        # Set In/Set Out -> Save must still persist the range.
        document = self.window._build_document()

        self.assertEqual(document.export_settings.get("range_in_ms"), 2167)
        self.assertEqual(document.export_settings.get("range_out_ms"), 4200)

    def test_build_document_without_trim_has_no_range(self):
        document = self.window._build_document()

        self.assertNotIn("range_in_ms", document.export_settings)
        self.assertNotIn("range_out_ms", document.export_settings)

    def test_restore_sync_sets_player_trim(self):
        self.window._sync_trim_from_settings(
            {"range_in_ms": 1000, "range_out_ms": 3000}
        )

        player = self.window._video_player
        self.assertEqual(player.get_trim_range(), (1000, 3000))
        self.assertIn("Trim:", player._trim_status.text())

    def test_restore_sync_resets_without_saved_range(self):
        player = self.window._video_player
        player.set_trim_in(1000)
        player.set_trim_out(3000)

        self.window._sync_trim_from_settings({})

        self.assertEqual(player.get_trim_range(), (0, 0))
        self.assertEqual(player._trim_status.text(), "No trim")

    def test_restore_sync_ignores_invalid_range(self):
        player = self.window._video_player
        player.set_trim_in(1000)
        player.set_trim_out(3000)

        self.window._sync_trim_from_settings(
            {"range_in_ms": 3000, "range_out_ms": 1000}
        )

        self.assertEqual(player.get_trim_range(), (0, 0))


if __name__ == "__main__":
    unittest.main()
