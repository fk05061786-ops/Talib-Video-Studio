"""Dynamic tests for the professional UI/UX layer (M7).

These require PySide6 and run against an offscreen Qt platform. They are
skipped when Qt is unavailable.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

try:
    from PySide6.QtWidgets import QApplication, QDockWidget

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestProfessionalWorkspaceUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.main_window import MainWindow

        self.window = MainWindow(config={})
        self.window.show()
        self.app.processEvents()
        self.actions = self.window.menuBar().actions()
        self.menus = {action.text(): action.menu() for action in self.actions}

    def tearDown(self):
        self.window._dirty = False
        self.window.close()
        self.app.processEvents()

    def _menu(self, title):
        return self.menus[title].actions()

    def test_menu_bar_has_core_menus(self):
        for title in ("File", "Edit", "View", "Workspace", "Help"):
            self.assertIn(title, self.menus)

    def test_view_menu_lists_every_panel(self):
        titles = [action.text() for action in self._menu("View")]
        for name in (
            "Project / Media Bin",
            "Source Monitor",
            "Effects",
            "Captions / Subtitles",
            "Effect Controls",
            "Color",
            "Export",
        ):
            self.assertIn(name, titles)

    def test_panel_action_toggles_dock_visibility(self):
        action = self._menu("View")[5]
        dock = self.window.findChild(QDockWidget, "color_dock")
        action.setChecked(False)
        self.app.processEvents()
        self.assertTrue(dock.isHidden())
        self.assertFalse(action.isChecked())
        action.setChecked(True)
        self.app.processEvents()
        self.assertFalse(dock.isHidden())
        self.assertTrue(action.isChecked())

    def test_workspace_state_round_trip_keeps_panels(self):
        action = self._menu("View")[5]
        action.setChecked(False)
        self.app.processEvents()
        state = self.window.workspace_state()
        self.assertFalse(state["panels"]["color_dock"])
        self.assertTrue(self.window.apply_workspace_state(state))
        dock = self.window.findChild(QDockWidget, "color_dock")
        self.assertTrue(dock.isHidden())

    def test_workspace_state_rejects_malformed_payload(self):
        self.assertFalse(self.window.apply_workspace_state({}))
        self.assertFalse(
            self.window.apply_workspace_state({"docks": "***", "splitter": "x"})
        )

    def test_reset_workspace_restores_default_panels(self):
        # Phase 2 Step 2.1 default Editing arrangement (Source top-left
        # quadrant, Project bottom-left). Polish pass: the right Color
        # column is closed in Editing (shown only by the Color preset),
        # so reset leaves color_dock hidden.
        self._menu("View")[5].setChecked(False)
        self.app.processEvents()
        self.assertTrue(self.window.reset_workspace())
        dock = self.window.findChild(QDockWidget, "color_dock")
        self.assertTrue(dock.isHidden())
        source = self.window.findChild(QDockWidget, "source_monitor_dock")
        self.assertFalse(source.isHidden())
        media_bin = self.window.findChild(QDockWidget, "media_bin_dock")
        self.assertFalse(media_bin.isHidden())
        self.assertEqual(self.window._active_workspace, "editing")

    def test_save_and_restore_workspace_session(self):
        self.assertTrue(self.window.save_workspace())
        self.assertTrue(self.window.restore_workspace())

    def test_dirty_indicator_tracks_edits(self):
        self.assertFalse(self.window._dirty)
        self.window.mark_dirty()
        self.assertTrue(self.window._dirty)
        self.assertTrue(self.window.windowTitle().startswith("*"))
        self.assertEqual(self.window._dirty_label.text(), "Unsaved changes")
        self.window.clear_dirty()
        self.assertFalse(self.window._dirty)
        self.assertFalse(self.window.windowTitle().startswith("*"))
        self.assertEqual(self.window._dirty_label.text(), "Saved")

    def test_timeline_status_label_counts_clips(self):
        self.assertEqual(self.window._timeline_status_label.text(), "Timeline: empty")
        timeline = self.window._timeline_panel
        timeline.add_clip_to_timeline(
            {
                "id": "c1",
                "name": "a.mp4",
                "path": "/tmp/a.mp4",
                "duration": 5000,
                "in_point_ms": 0,
                "out_point_ms": 5000,
                "speed": 1.0,
            },
            0,
            0,
        )
        self.app.processEvents()
        self.assertEqual(self.window._timeline_status_label.text(), "Timeline: 1 clip(s)")

    def test_project_round_trip_restores_workspace(self):
        from src.core.project_file import load_project

        self._menu("View")[5].setChecked(False)
        self.window._timeline_panel._track_height_spin.setValue(110)
        self.app.processEvents()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.tvs"
            self.assertTrue(self.window._write_project(path, update_path=True))
            document, info = load_project(path)
            self.assertIsNotNone(document, info)
            self.window._restore_document(document, path)
            self.app.processEvents()
        dock = self.window.findChild(QDockWidget, "color_dock")
        self.assertTrue(dock.isHidden())
        self.assertEqual(self.window._timeline_panel._track_height, 110)
        self.assertEqual(self.window._timeline_panel._track_height_spin.value(), 110)

    def test_track_height_control_updates_timeline(self):
        timeline = self.window._timeline_panel
        timeline._track_height_spin.setValue(120)
        self.assertEqual(timeline._track_height, 120)
        timeline._track_height_spin.setValue(20)
        self.assertEqual(timeline._track_height, 40)

    def test_marker_menu_actions_exist(self):
        timeline = self.window._timeline_panel
        titles = [action.text() for action in timeline._marker_btn.menu().actions()]
        self.assertEqual(
            titles, ["Add Marker", "Rename Marker...", "Delete Marker"]
        )

    def test_monitor_exposes_frame_and_fullscreen_controls(self):
        player = self.window._video_player
        for name in (
            "prev_frame_btn",
            "next_frame_btn",
            "fullscreen_btn",
            "monitor_timecode",
        ):
            self.assertTrue(hasattr(player, name), name)

    def test_monitor_timecode_follows_preview_position(self):
        player = self.window._video_player
        player.set_preview_active(True)
        player._on_preview_position(1500)
        self.assertEqual(player._preview_position_ms, 1500)
        self.assertNotEqual(player.monitor_timecode.text(), "00:00:00:00")

    def test_fullscreen_toggle_round_trips(self):
        player = self.window._video_player
        player._toggle_fullscreen(True)
        self.app.processEvents()
        self.assertTrue(player._video_widget.isFullScreen())
        player._toggle_fullscreen(False)
        self.app.processEvents()
        self.assertFalse(player._video_widget.isFullScreen())


if __name__ == "__main__":
    unittest.main()
