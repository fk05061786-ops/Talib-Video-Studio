"""C3 UI tests: Color panel LUT import + export-panel settings round-trip."""

import os
import tempfile
import unittest
from pathlib import Path

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False

VALID_CUBE = "TITLE t\nLUT_3D_SIZE 2\n0 0 0\n1 0 0\n0 1 0\n1 1 0\n0 0 1\n1 0 1\n0 1 1\n1 1 1\n"


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestLutPanels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.cube = root / "swap.cube"
        self.cube.write_text(VALID_CUBE, encoding="utf-8")
        self.bogus = root / "bogus.cube"
        self.bogus.write_text("nope\n", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_color_panel_apply_and_clear_lut(self):
        from src.ui.panels.workspace import ColorPanel

        panel = ColorPanel()
        panel.show()
        self.app.processEvents()
        try:
            seen = []
            panel.lut_path_changed.connect(seen.append)
            self.assertTrue(panel.apply_lut_file(str(self.cube)))
            self.assertEqual(seen, [str(self.cube)])
            self.assertEqual(panel._lut_label.text(), "swap.cube")
            panel._clear_lut()
            self.assertEqual(seen[-1], "")
            self.assertEqual(panel._lut_label.text(), "No LUT")
        finally:
            panel.close()
            panel.deleteLater()
            self.app.processEvents()

    def test_color_panel_rejects_invalid_cube(self):
        from src.ui.panels.workspace import ColorPanel

        panel = ColorPanel()
        panel.show()
        self.app.processEvents()
        try:
            seen = []
            panel.lut_path_changed.connect(seen.append)
            self.assertFalse(panel.apply_lut_file(str(self.bogus)))
            self.assertEqual(seen, [])
            self.assertIsNone(panel._lut_path)
        finally:
            panel.close()
            panel.deleteLater()
            self.app.processEvents()

    def test_export_panel_lut_settings_round_trip(self):
        from src.ui.panels.export_panel import ExportPanel

        panel = ExportPanel()
        panel.show()
        self.app.processEvents()
        try:
            panel.set_export_settings({"lut_path": str(self.cube)})
            self.assertEqual(panel.current_settings()["lut_path"], str(self.cube))
            # Partial settings without the key must not wipe the LUT.
            panel.set_export_settings({})
            self.assertEqual(panel.current_settings()["lut_path"], str(self.cube))
            panel.set_export_settings({"lut_path": None})
            self.assertIsNone(panel.current_settings()["lut_path"])
        finally:
            panel.close()
            panel.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
