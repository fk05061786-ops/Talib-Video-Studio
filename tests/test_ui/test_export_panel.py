"""Export panel flow tests (need PySide6 and FFmpeg)."""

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
class TestExportPanelFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "clip.mp4"
        self.output = self.root / "rendered.mp4"

    def tearDown(self):
        self.temp.cleanup()

    def _make_clip(self) -> None:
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

    @unittest.skipUnless(HAS_FFMPEG, "real ffmpeg/ffprobe not installed on PATH")
    def test_timeline_export_uses_the_selected_preset_codec(self):
        from src.ui.panels import export_panel as export_panel_module
        from src.ui.panels.export_panel import ExportPanel
        from src.core.export_helpers import EXPORT_GUARD

        self._make_clip()
        panel = ExportPanel()
        sequence = {
            "clips": [
                {
                    "id": "a", "path": str(self.source), "start": 0,
                    "duration": 1000, "track_index": 0, "in_point_ms": 0,
                    "out_point_ms": 1000, "speed": 1.0,
                }
            ],
            "fps": 10,
            "resolution": "160x120",
            "transitions": [],
            "muted_tracks": [],
            "track_types": {0: "video"},
        }
        panel.set_sequence_provider(lambda: sequence)
        panel.set_export_settings(
            {
                "output_path": str(self.output),
                "preset": "hevc_1080p",
            }
        )
        results = []
        panel.export_completed.connect(lambda ok, msg: results.append((ok, msg)))
        with mock.patch.object(export_panel_module.QMessageBox, "information"):
            panel._start_export()
            deadline = time.time() + 120
            while not results and time.time() < deadline:
                self.app.processEvents()
                time.sleep(0.05)
        self.assertTrue(results, "export did not finish")
        self.assertTrue(results[0][0], results[0][1])
        self.assertTrue(self.output.is_file())
        self.assertFalse(EXPORT_GUARD.active)
        probe = subprocess.run(
            [
                shutil.which("ffprobe"), "-v", "error", "-select_streams", "v",
                "-show_entries", "stream=codec_name,width,height",
                "-of", "csv=p=0", str(self.output),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        fields = probe.stdout.strip().splitlines()[0].split(",")
        self.assertEqual(fields[0], "hevc")
        # The preset defines the output geometry for timeline exports.
        self.assertEqual((fields[1], fields[2]), ("1920", "1080"))
        panel.shutdown()


if __name__ == "__main__":
    unittest.main()
