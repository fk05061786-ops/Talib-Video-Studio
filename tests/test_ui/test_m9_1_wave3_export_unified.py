"""M9.1 wave 3: toolbar export delegates to the single ExportPanel path.

These require PySide6 and run against an offscreen Qt platform. They are
skipped automatically when PySide6 is missing.
"""

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestToolbarExportDelegatesToPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "clip.mp4"
        subprocess.run(
            [
                shutil.which("ffmpeg"), "-y", "-v", "error", "-f", "lavfi",
                "-i", "testsrc=duration=1:size=160x120:rate=10",
                "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=1",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest", str(self.source),
            ],
            capture_output=True,
            check=True,
        )

    def tearDown(self):
        self.temp.cleanup()

    @unittest.skipUnless(HAS_FFMPEG, "real ffmpeg/ffprobe not installed on PATH")
    def test_handle_export_runs_through_panel_and_produces_file(self):
        from src.ui import main_window as main_window_module
        from src.ui.main_window import MainWindow
        from src.ui.panels import export_panel as export_panel_module

        try:
            window = MainWindow(config={})
        except Exception as exc:  # pragma: no cover - multimedia backend
            self.skipTest(f"MainWindow could not start offscreen: {exc}")
        panel = window._export_panel
        output = self.root / "toolbar_export.mp4"
        try:
            window._video_player.get_trim_range = lambda: (0, 0)
            # A real source file lets the shared path take the single-file
            # branch; the panel's own sequence provider stays untouched.
            window._video_player._media_path = self.source
            dialog = {"output_path": str(output)}
            # Mocks must cover every wait loop: finished_export is queued, so
            # the completion dialog fires after the output file appears.
            with mock.patch.object(
                main_window_module, "show_export_dialog", return_value=dialog
            ), mock.patch.object(
                export_panel_module.QMessageBox, "information"
            ), mock.patch.object(
                export_panel_module.QMessageBox, "critical"
            ), mock.patch.object(
                export_panel_module.QMessageBox, "warning"
            ):
                window.handle_export()
                self.assertIsNone(
                    getattr(window, "_export_thread", None),
                    "toolbar export must not keep its own worker",
                )
                self.assertTrue(
                    panel._is_exporting, "panel did not take over the export"
                )
                deadline = time.time() + 120
                while not output.is_file() and time.time() < deadline:
                    self.app.processEvents()
                    time.sleep(0.05)
                self.assertTrue(output.is_file(), "toolbar export produced no file")
                deadline = time.time() + 30
                while panel._is_exporting and time.time() < deadline:
                    self.app.processEvents()
                    time.sleep(0.05)
                self.assertFalse(panel._is_exporting)
                self.assertTrue(window.export_btn.isEnabled())
                self.assertTrue(window.import_btn.isEnabled())
                self.assertFalse("start_sec" in panel._current_settings)
        finally:
            window._dirty = False
            window.close()
            window.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
