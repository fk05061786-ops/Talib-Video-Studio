"""C1 UI tests: the sequence provider must carry the export range.

Set In/Set Out on the program monitor define the export range; the
data handed to the export panel must include it, and a range saved in
the project must be used when no live trim is set.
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
class TestExportRangeProvider(unittest.TestCase):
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

    def test_live_trim_becomes_export_range_and_persists(self):
        player = self.window._video_player
        player.set_trim_in(1000)
        player.set_trim_out(4000)
        # Regression: the trim status label must be a real QLabel.
        self.assertIn("Trim:", player._trim_status.text())

        data = self.window._sequence_export_data()

        self.assertEqual(data.get("range_in_ms"), 1000)
        self.assertEqual(data.get("range_out_ms"), 4000)
        settings = self.window._export_panel._current_settings
        self.assertEqual(settings.get("range_in_ms"), 1000)
        self.assertEqual(settings.get("range_out_ms"), 4000)

    def test_saved_range_used_without_live_trim(self):
        self.window._project.settings["range_in_ms"] = 500
        self.window._project.settings["range_out_ms"] = 2500

        data = self.window._sequence_export_data()

        self.assertEqual(data.get("range_in_ms"), 500)
        self.assertEqual(data.get("range_out_ms"), 2500)

    def test_no_range_keys_when_nothing_set(self):
        data = self.window._sequence_export_data()
        self.assertNotIn("range_in_ms", data)
        self.assertNotIn("range_out_ms", data)


if __name__ == "__main__":
    unittest.main()
