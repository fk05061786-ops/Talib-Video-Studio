"""Solo button tests (QA item: S button on track headers).

Every track header carries a checkable "S" button next to M/L/V.
Toggling it soloes/unsoloes the track in the panel state (multiple
tracks may be soloed at once), emits ``track_solo_changed``, lands in
undo snapshots, and restores on undo.
"""

import os
import unittest

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestTimelineSoloButton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.panels.timeline import TimelinePanel

        self.panel = TimelinePanel()
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def test_s_button_exists_on_every_header(self):
        self.assertTrue(self.panel._track_headers)
        for header in self.panel._track_headers:
            self.assertEqual(header.solo_btn.text(), "S")
            self.assertTrue(header.solo_btn.isCheckable())
            self.assertEqual(header.mute_btn.text(), "M")
            self.assertEqual(header.lock_btn.text(), "L")
            self.assertEqual(header.visibility_btn.text(), "V")

    def test_solo_toggle_multiple_and_off(self):
        headers = self.panel._track_headers
        # Default tracks are V2(0), V1(1), A1(2), A2(3).
        events = []
        self.panel.track_solo_changed.connect(
            lambda index, value: events.append((index, value))
        )

        headers[2].solo_btn.setChecked(True)
        self.assertEqual(self.panel.get_solo_tracks(), [2])
        self.assertTrue(self.panel.is_track_soloed(2))
        self.assertEqual(self.panel.snapshot().solo_tracks, [2])

        headers[3].solo_btn.setChecked(True)
        self.assertEqual(self.panel.get_solo_tracks(), [2, 3])

        headers[2].solo_btn.setChecked(False)
        self.assertEqual(self.panel.get_solo_tracks(), [3])
        self.assertFalse(self.panel.is_track_soloed(2))
        self.assertEqual(events, [(2, True), (3, True), (2, False)])

    def test_solo_survives_undo_redo(self):
        headers = self.panel._track_headers
        headers[2].solo_btn.setChecked(True)
        headers[2].solo_btn.setChecked(False)
        self.assertEqual(self.panel.get_solo_tracks(), [])

        self.panel.undo()
        self.assertEqual(self.panel.get_solo_tracks(), [2])
        self.assertTrue(headers[2].solo_btn.isChecked())

        self.panel.redo()
        self.assertEqual(self.panel.get_solo_tracks(), [])
        self.assertFalse(headers[2].solo_btn.isChecked())


if __name__ == "__main__":
    unittest.main()
