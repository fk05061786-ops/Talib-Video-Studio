"""M9.1 wave 5: preview position signal overflow guard and fps validation.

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
class TestPreviewPositionGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.preview_engine import PreviewEngine

        self.engine = PreviewEngine()

    def test_default_fps_is_sane(self):
        self.assertEqual(self.engine._fps, 30.0)

    def test_set_project_rejects_absurd_fps(self):
        self.engine.set_project(60, "1920x1080")
        self.assertEqual(self.engine._fps, 60.0)
        self.engine.set_project(0.001, "1920x1080")
        self.assertEqual(self.engine._fps, 60.0)
        self.engine.set_project(float("nan"), "1920x1080")
        self.assertEqual(self.engine._fps, 60.0)
        self.engine.set_project(500, "1920x1080")
        self.assertEqual(self.engine._fps, 60.0)

    def test_timeline_data_rejects_tiny_project_fps(self):
        data = {
            "clips": [
                {"id": "c", "start": 0, "duration": 1000, "track_index": 0}
            ],
            "fps": 0.001,
            "resolution": "1920x1080",
        }
        self.engine.set_state_provider(lambda: data)
        _raw, _state, fps, _resolution, _types, _defaults = (
            self.engine._timeline_data()
        )
        self.assertEqual(fps, 30.0)

    def test_emit_position_clamps_huge_frames_to_int32(self):
        received = []
        self.engine.position_changed.connect(received.append)
        self.engine._emit_position(10**9)
        self.assertEqual(received[-1], 2147483647)

    def test_emit_position_normal_path_unchanged(self):
        received = []
        self.engine.position_changed.connect(received.append)
        self.engine._emit_position(45)
        self.assertEqual(received[-1], 1500)


if __name__ == "__main__":
    unittest.main()
