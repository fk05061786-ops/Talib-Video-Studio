"""Item 5 regression tests: encoder + LUT UI state restore on load.

A saved hardware encoder (settings["codec"]) must reappear in the
Export panel encoder combo after reopening the project, and the loaded
LUT path must be mirrored into the Color panel. Previously the combo
stayed on Auto and the Color panel kept showing "No LUT" even though
both values were present in the .tvs file.
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestRestoreEncoderLut(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="restore_enc_lut_"))
        self.cube = self.tmp / "my_lut.cube"
        self.cube.write_text("LUT_3D_SIZE 2\n0 0 0\n1 1 1\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _window(self):
        from src.ui.main_window import MainWindow

        window = MainWindow(config={})
        window.show()
        self.app.processEvents()
        return window

    def _close(self, window):
        window._dirty = False
        window.close()
        self.app.processEvents()

    def _save(self, window, name):
        from src.core.project_file import save_project

        target = self.tmp / name
        ok, msg = save_project(target, window._build_document())
        self.assertTrue(ok, msg)
        return target

    def _restore(self, window, target):
        from src.core.project_file import load_project

        document, msg = load_project(target)
        self.assertIsNotNone(document, msg)
        window._restore_document(document, target)
        self.app.processEvents()

    def test_encoder_and_lut_survive_save_reopen(self):
        first = self._window()
        try:
            first._export_panel.set_export_settings(
                {"codec": "h264_amf", "lut_path": str(self.cube)}
            )
            target = self._save(first, "enc_lut.tvs")
        finally:
            self._close(first)

        second = self._window()
        try:
            self._restore(second, target)
            panel = second._export_panel
            self.assertEqual(
                panel._encoder_combo.currentText(), "AMD AMF (h264_amf)"
            )
            self.assertEqual(panel.current_settings().get("codec"), "h264_amf")
            self.assertEqual(panel.current_settings().get("lut_path"), str(self.cube))
            self.assertEqual(second._color_panel._lut_path, str(self.cube))
            self.assertEqual(second._color_panel._lut_label.text(), "my_lut.cube")
        finally:
            self._close(second)

    def test_auto_and_no_lut_reset_previous_project_state(self):
        first = self._window()
        try:
            first._export_panel.set_export_settings(
                {"codec": "h264_amf", "lut_path": str(self.cube)}
            )
            with_encoder = self._save(first, "with_encoder.tvs")
        finally:
            self._close(first)

        plain = self._window()
        try:
            without_encoder = self._save(plain, "plain.tvs")
        finally:
            self._close(plain)

        window = self._window()
        try:
            self._restore(window, with_encoder)
            self.assertEqual(
                window._export_panel._encoder_combo.currentText(),
                "AMD AMF (h264_amf)",
            )
            self._restore(window, without_encoder)
            panel = window._export_panel
            self.assertEqual(
                panel._encoder_combo.currentText(),
                "Auto (GPU if available, else CPU)",
            )
            self.assertEqual(panel.current_settings().get("codec"), "auto")
            self.assertIsNone(window._color_panel._lut_path)
            self.assertEqual(window._color_panel._lut_label.text(), "No LUT")
        finally:
            self._close(window)

    def test_old_project_without_keys_resets_encoder_and_lut(self):
        # Projects saved before these keys existed carry neither
        # "codec" nor "lut_path"; restoring one must reset both widgets
        # instead of leaking the previous project's values.
        from src.core.project_file import (
            ProjectDocument,
            load_project,
            save_project,
        )

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "old.tvs"
            ok, _msg = save_project(
                target,
                ProjectDocument(name="Old", export_settings={"fps": 30}),
            )
            self.assertTrue(ok)
            document, _msg = load_project(target)
            self.assertIsNotNone(document)
            self.assertNotIn("codec", document.export_settings)
            self.assertNotIn("lut_path", document.export_settings)

            window = self._window()
            try:
                window._export_panel.set_export_settings(
                    {"codec": "h264_amf", "lut_path": str(self.cube)}
                )
                window._color_panel.set_lut_path(str(self.cube))
                window._restore_document(document, target)
                self.app.processEvents()
                panel = window._export_panel
                self.assertEqual(
                    panel._encoder_combo.currentText(),
                    "Auto (GPU if available, else CPU)",
                )
                self.assertIsNone(panel.current_settings().get("lut_path"))
                self.assertIsNone(window._color_panel._lut_path)
                self.assertEqual(window._color_panel._lut_label.text(), "No LUT")
            finally:
                self._close(window)

    def test_partial_settings_without_codec_keep_encoder(self):
        from src.ui.panels.export_panel import ExportPanel

        panel = ExportPanel()
        panel.show()
        self.app.processEvents()
        try:
            panel.set_export_settings({"codec": "h264_amf"})
            # Partial dicts (import path) must not wipe the encoder.
            panel.set_export_settings({"fps": 30})
            self.assertEqual(
                panel._encoder_combo.currentText(), "AMD AMF (h264_amf)"
            )
            # The async encoder probe finishing later must keep it too.
            panel._apply_encoders(["h264_amf", "hevc_amf"])
            self.assertEqual(
                panel._encoder_combo.currentText(), "AMD AMF (h264_amf)"
            )
            self.assertEqual(panel.current_settings().get("codec"), "h264_amf")
            # Explicitly returning to Auto stores the "auto" token.
            panel._encoder_combo.setCurrentText(
                "Auto (GPU if available, else CPU)"
            )
            self.assertEqual(panel.current_settings().get("codec"), "auto")
        finally:
            panel.close()
            panel.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
