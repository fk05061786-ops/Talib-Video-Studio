"""QMouseEvent.pos() deprecation regression tests (Cleanup 4).

``QMouseEvent.pos()`` (and the QWheelEvent/QDropEvent equivalents) are
deprecated in PySide6; calling them emits DeprecationWarning. Timeline
mouse handling must use ``event.position().toPoint()`` instead. The
source scan fails if a ``.pos()`` call creeps back, and the behavioral
test drives real ruler scrub + clip press with DeprecationWarning
promoted to an error.
"""

import os
import re
import unittest
import warnings
from pathlib import Path

try:
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False

SRC_DIR = Path(__file__).resolve().parents[2] / "src"


class TestNoDeprecatedPosCall(unittest.TestCase):
    def test_src_has_no_pos_calls(self):
        # VisualClipItem.mousePressEvent receives a QGraphicsSceneMouseEvent,
        # whose pos() (scene position) is not deprecated and has no
        # position() replacement — that one call is allowed.
        allowed = "x = event.pos().x()"
        pattern = re.compile(r"\.pos\s*\(")
        offenders = []
        for path in sorted(SRC_DIR.rglob("*.py")):
            for lineno, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), start=1
            ):
                if pattern.search(line) and allowed not in line:
                    offenders.append(f"{path.relative_to(SRC_DIR)}:{lineno}: {line.strip()}")
        self.assertEqual(offenders, [])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestTimelineMouseWithoutDeprecationWarnings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.panels.timeline import RULER_HEIGHT, TimelinePanel

        self.ruler_height = RULER_HEIGHT
        self.panel = TimelinePanel()
        self.panel.resize(1400, 500)
        self.panel.show()
        self.app.processEvents()
        self.view = self.panel.view

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def _scene_pos(self, x, y):
        return self.view.mapFromScene(QPointF(float(x), float(y)))

    def _add_clip(self, track, start, duration=12000):
        clip = {
            "id": f"clip_{track}_{start}",
            "name": "a.mp4",
            "path": "",
            "duration": duration,
            "in_point_ms": 0,
            "out_point_ms": duration,
            "speed": 1.0,
        }
        item = self.panel.add_clip_to_timeline(clip, track, start)
        self.assertIsNotNone(item)
        return item

    def test_ruler_scrub_and_clip_press_raise_no_deprecation(self):
        from src.ui.panels.timeline import LANE_TOP_OFFSET

        self._add_clip(0, 0)
        mid_ruler = self.ruler_height / 2.0
        with warnings.catch_warnings():
            warnings.simplefilter("error", DeprecationWarning)
            QTest.mousePress(
                self.view.viewport(),
                Qt.LeftButton,
                Qt.NoModifier,
                self._scene_pos(200, mid_ruler),
            )
            self.app.processEvents()
            QTest.mouseMove(
                self.view.viewport(), self._scene_pos(500, mid_ruler)
            )
            self.app.processEvents()
            QTest.mouseRelease(
                self.view.viewport(),
                Qt.LeftButton,
                Qt.NoModifier,
                self._scene_pos(500, mid_ruler),
            )
            self.app.processEvents()
            # Clip press goes through VisualClipItem.mousePressEvent (pos site).
            QTest.mouseClick(
                self.view.viewport(),
                Qt.LeftButton,
                Qt.NoModifier,
                self._scene_pos(50, LANE_TOP_OFFSET + 10),
            )
            self.app.processEvents()
        self.assertGreater(self.panel.get_playhead(), 0)


if __name__ == "__main__":
    unittest.main()
