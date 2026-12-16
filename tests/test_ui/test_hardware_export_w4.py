"""Phase W4 UI tests: encoder selector in Export panel + export dialog."""

import os
import unittest
from pathlib import Path

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    HAS_QT = True
except Exception:  # pragma: no cover - environment without Qt
    HAS_QT = False

EXPECTED_ITEMS = [
    ("Auto (GPU if available, else CPU)", "auto"),
    ("CPU (libx264 \u2014 Compatible)", "libx264"),
    ("NVIDIA NVENC (h264_nvenc)", "h264_nvenc"),
    ("Intel QuickSync (h264_qsv)", "h264_qsv"),
    ("AMD AMF (h264_amf)", "h264_amf"),
]


def combo_items(combo):
    return [
        (combo.itemText(i), combo.itemData(i)) for i in range(combo.count())
    ]


def item_enabled(combo, data):
    return combo.model().item(combo.findData(data)).isEnabled()


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestHardwareExportW4UI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def _close(self, widget):
        widget.close()
        widget.deleteLater()
        self.app.processEvents()

    def _panel(self):
        from src.ui.panels.export_panel import ExportPanel

        panel = ExportPanel()
        panel.resize(460, 900)
        panel.show()
        self.app.processEvents()
        return panel

    def test_panel_items_and_default_auto(self):
        panel = self._panel()
        try:
            self.assertEqual(combo_items(panel._encoder_combo), EXPECTED_ITEMS)
            self.assertEqual(panel._encoder_combo.currentData(), "auto")
            self.assertEqual(
                panel._encoder_status_label.objectName(), "encoder-status-label"
            )
            self.assertEqual(
                panel.current_settings().get("codec"), "auto"
            )
        finally:
            self._close(panel)

    def test_apply_encoders_dict_enables_only_verified(self):
        panel = self._panel()
        try:
            panel._apply_encoders(
                {"h264_nvenc": False, "h264_qsv": False, "h264_amf": True}
            )
            combo = panel._encoder_combo
            self.assertTrue(item_enabled(combo, "auto"))
            self.assertTrue(item_enabled(combo, "libx264"))
            self.assertFalse(item_enabled(combo, "h264_nvenc"))
            self.assertFalse(item_enabled(combo, "h264_qsv"))
            self.assertTrue(item_enabled(combo, "h264_amf"))
            self.assertEqual(
                panel._encoder_status_label.text(),
                "Available: AMD AMF (h264_amf)",
            )
        finally:
            self._close(panel)

    def test_apply_encoders_none_verified_cpu_only_status(self):
        panel = self._panel()
        try:
            panel._apply_encoders({"h264_nvenc": False, "h264_qsv": False, "h264_amf": False})
            combo = panel._encoder_combo
            self.assertTrue(item_enabled(combo, "auto"))
            self.assertTrue(item_enabled(combo, "libx264"))
            self.assertEqual(
                panel._encoder_status_label.text(), "CPU Only (libx264)"
            )
        finally:
            self._close(panel)

    def test_apply_encoders_legacy_list_compat(self):
        panel = self._panel()
        try:
            panel.set_export_settings({"codec": "h264_amf"})
            panel._apply_encoders(["h264_amf", "hevc_amf"])
            self.assertEqual(
                panel._encoder_combo.currentText(), "AMD AMF (h264_amf)"
            )
            self.assertEqual(panel.current_settings().get("codec"), "h264_amf")
            self.assertEqual(
                panel._encoder_status_label.text(),
                "Available: AMD AMF (h264_amf)",
            )
        finally:
            self._close(panel)

    def test_current_settings_and_roundtrip(self):
        panel = self._panel()
        try:
            combo = panel._encoder_combo
            combo.setCurrentIndex(combo.findData("libx264"))
            self.assertEqual(panel.current_settings().get("codec"), "libx264")
            combo.setCurrentIndex(combo.findData("h264_qsv"))
            self.assertEqual(
                panel.current_settings().get("codec"), "h264_qsv"
            )
            panel.set_export_settings({"codec": "h264_nvenc"})
            self.assertEqual(combo.currentData(), "h264_nvenc")
            panel.set_export_settings({"codec": None})
            self.assertEqual(combo.currentData(), "auto")
            # Unknown legacy codec stays reachable.
            panel.set_export_settings({"codec": "hevc_nvenc"})
            self.assertEqual(combo.currentText(), "hevc_nvenc")
            self.assertEqual(
                panel.current_settings().get("codec"), "hevc_nvenc"
            )
        finally:
            self._close(panel)

    def test_dialog_selector(self):
        from src.ui.dialogs import ExportSettingsDialog

        dialog = ExportSettingsDialog(Path("clip.mp4"))
        dialog.show()
        self.app.processEvents()
        try:
            self.assertEqual(combo_items(dialog._encoder_combo), EXPECTED_ITEMS)
            self.assertEqual(dialog._encoder_combo.currentData(), "auto")
            self.assertEqual(dialog.export_settings().get("codec"), "auto")
            dialog._encoder_combo.setCurrentIndex(
                dialog._encoder_combo.findData("libx264")
            )
            self.assertEqual(dialog.export_settings().get("codec"), "libx264")
            dialog._apply_encoders(
                {"h264_nvenc": True, "h264_qsv": False, "h264_amf": True}
            )
            self.assertEqual(
                dialog._encoder_status_label.text(),
                "Available: NVIDIA NVENC (h264_nvenc)",
            )
            self.assertFalse(item_enabled(dialog._encoder_combo, "h264_qsv"))
        finally:
            self._close(dialog)


if __name__ == "__main__":
    unittest.main()
