"""M9.1 wave 2: export slider value labels and live preview refresh.

These require PySide6 and run against an offscreen Qt platform. They are
skipped automatically when PySide6 is missing.
"""

import os
import unittest

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestSliderValueLabels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.panels.export_panel import ExportPanel

        self.panel = ExportPanel()

    def tearDown(self):
        self.panel.deleteLater()
        self.app.processEvents()

    def readout(self, slider):
        return self.panel._slider_readouts[slider]

    def test_speed_label_shows_multiplier(self):
        self.assertEqual(self.readout(self.panel._speed_slider).text(), "1.0x")
        self.panel._speed_slider.setValue(7)
        self.assertEqual(self.readout(self.panel._speed_slider).text(), "1.4x")
        self.panel._speed_slider.setValue(10)
        self.assertEqual(self.readout(self.panel._speed_slider).text(), "2.0x")

    def test_volume_label_shows_percent(self):
        self.panel._volume_slider.setValue(150)
        self.assertEqual(self.readout(self.panel._volume_slider).text(), "150%")

    def test_grade_labels_show_signed_and_percent(self):
        self.panel._brightness_slider.setValue(25)
        self.panel._brightness_slider.setValue(-30)
        self.assertEqual(self.readout(self.panel._brightness_slider).text(), "-30")
        self.panel._contrast_slider.setValue(130)
        self.assertEqual(self.readout(self.panel._contrast_slider).text(), "130%")
        self.panel._saturation_slider.setValue(85)
        self.assertEqual(self.readout(self.panel._saturation_slider).text(), "85%")
        self.panel._vibrance_slider.setValue(-10)
        self.assertEqual(self.readout(self.panel._vibrance_slider).text(), "-10")

    def test_chroma_and_proxy_labels_show_percent(self):
        self.panel._chroma_similarity_slider.setValue(45)
        self.assertEqual(
            self.readout(self.panel._chroma_similarity_slider).text(), "45%"
        )
        self.panel._chroma_blend_slider.setValue(12)
        self.assertEqual(self.readout(self.panel._chroma_blend_slider).text(), "12%")
        self.panel._proxy_scale_slider.setValue(75)
        self.assertEqual(self.readout(self.panel._proxy_scale_slider).text(), "75%")

    def test_settings_follow_sliders_and_signal_emits(self):
        received = []
        self.panel.export_settings_changed.connect(received.append)
        self.panel._speed_slider.setValue(7)
        self.panel._volume_slider.setValue(150)
        self.app.processEvents()
        settings = self.panel.current_settings()
        self.assertAlmostEqual(settings["speed"], 1.4)
        self.assertAlmostEqual(settings["volume"], 1.5)
        self.assertTrue(received, "export_settings_changed was not emitted")

    def test_programmatic_settings_update_labels(self):
        self.panel.set_export_settings({"speed": 1.6, "volume": 0.5})
        self.assertEqual(self.readout(self.panel._speed_slider).text(), "1.6x")
        self.assertEqual(self.readout(self.panel._volume_slider).text(), "50%")


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestSliderPreviewRefresh(unittest.TestCase):
    """The user-visible part: moving a slider must refresh the preview."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_slider_change_refreshes_preview_engine(self):
        from src.ui.main_window import MainWindow

        try:
            window = MainWindow(config={})
        except Exception as exc:  # pragma: no cover - multimedia backend
            self.skipTest(f"MainWindow could not start offscreen: {exc}")
        try:
            calls = []
            engine = window._preview_engine
            engine.invalidate_cache = lambda: calls.append("invalidate")
            engine.seek = lambda frame: calls.append(("seek", int(frame)))
            self.app.processEvents()
            window._export_panel._brightness_slider.setValue(40)
            self.app.processEvents()
            self.assertIn("invalidate", calls)
            seeks = [call for call in calls if isinstance(call, tuple)]
            self.assertTrue(seeks, "preview seek was not triggered by slider")
        finally:
            window._dirty = False
            window.close()


if __name__ == "__main__":
    unittest.main()
