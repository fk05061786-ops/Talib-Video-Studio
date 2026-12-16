"""A1 regression tests: a cancelled export must say "cancelled", not
"failed", and must not pop the "Export Failed" dialog. Real failures
keep the failed status + dialog; success keeps the complete path.
"""

import os
import unittest
from pathlib import Path
from unittest import mock

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestExportCancelStatus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.panels.export_panel import ExportPanel

        self.panel = ExportPanel()
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def _finish(self, success, message, cancelled=False):
        from src.ui.panels import export_panel as panel_module

        with mock.patch.object(panel_module.QMessageBox, "information") as info, \
                mock.patch.object(panel_module.QMessageBox, "critical") as crit:
            self.panel._on_export_finished(success, message, cancelled)
            self.app.processEvents()
            return info, crit

    def test_cancelled_shows_cancelled_without_dialog(self):
        info, crit = self._finish(False, "Export cancelled by user.", True)
        self.assertEqual(
            self.panel._progress_label.text(), "Export Status: cancelled"
        )
        crit.assert_not_called()
        info.assert_not_called()
        self.assertTrue(self.panel._error_details.isHidden())

    def test_failure_shows_failed_with_dialog(self):
        info, crit = self._finish(False, "ffmpeg exploded", False)
        self.assertEqual(
            self.panel._progress_label.text(), "Export Status: failed"
        )
        crit.assert_called_once()
        self.assertEqual(crit.call_args.args[1], "Export Failed")
        info.assert_not_called()
        self.assertFalse(self.panel._error_details.isHidden())

    def test_success_shows_complete_with_dialog(self):
        info, crit = self._finish(True, "Export completed successfully.", False)
        self.assertEqual(
            self.panel._progress_label.text(), "Export Status: complete"
        )
        # The complete notice is deliberately non-modal so it cannot
        # swallow a main-window quit request (close responsiveness).
        info.assert_not_called()
        crit.assert_not_called()
        box = self.panel._export_complete_box
        self.assertIsNotNone(box)
        self.assertEqual(box.windowTitle(), "Export Complete")
        self.assertFalse(box.isModal())
        self.assertTrue(box.isVisible())
        box.close()


class _FakeRenderer:
    def __init__(self, result):
        self._result = result

    def render(self, *args, **kwargs):
        return self._result


class _FakeExporter:
    def __init__(self, result):
        self._result = result

    def export_video(self, *args, **kwargs):
        return self._result


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestWorkerCancelledFlag(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def _capture(self, worker):
        seen = []
        worker.finished_export.connect(
            lambda ok, msg, cancelled: seen.append((ok, msg, cancelled))
        )
        return seen

    def test_sequence_worker_reports_cancelled(self):
        from src.utils.ffmpeg import SequenceRenderWorker

        worker = SequenceRenderWorker(
            _FakeRenderer((False, "Export cancelled by user.")),
            [],
            Path("out.mp4"),
        )
        seen = self._capture(worker)
        worker.cancel()
        worker.run()
        self.assertEqual(seen, [(False, "Export cancelled by user.", True)])

    def test_sequence_worker_failure_is_not_cancelled(self):
        from src.utils.ffmpeg import SequenceRenderWorker

        worker = SequenceRenderWorker(
            _FakeRenderer((False, "ffmpeg exploded")), [], Path("out.mp4")
        )
        seen = self._capture(worker)
        worker.cancel()
        worker.run()
        self.assertEqual(seen, [(False, "ffmpeg exploded", False)])

    def test_single_file_worker_reports_cancelled(self):
        from src.utils.ffmpeg import ExportWorkerThread

        worker = ExportWorkerThread(
            _FakeExporter((False, "Export cancelled by user.")),
            Path("in.mp4"),
            Path("out.mp4"),
        )
        seen = self._capture(worker)
        worker.cancel()
        worker.run()
        self.assertEqual(seen, [(False, "Export cancelled by user.", True)])


if __name__ == "__main__":
    unittest.main()
