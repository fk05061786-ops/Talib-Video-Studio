"""Premiere 3-top layout pass: Source | Program | Effect Controls on
top (EC as its own right dock, separated from Source), MediaBin +
Timeline bottom, compact Source Monitor controls with Append, Media
Bin icon duration badges, and zero QSS parse warnings.
"""

import os
import re
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _expanded_sheet() -> str:
    from src.ui.colors import expand

    text = (ROOT / "src" / "ui" / "theme.qss").read_text(encoding="utf-8")
    for placeholder, name in (
        ("__SPIN_UP__", "spin_up.png"),
        ("__SPIN_DOWN__", "spin_down.png"),
    ):
        asset = (ROOT / "src" / "ui" / "assets" / name).as_posix()
        text = text.replace(placeholder, asset)
    return expand(text)


try:
    from PySide6.QtWidgets import QApplication, QDockWidget

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


def _media_clip(cid, name, path, duration=2.0):
    from src.app.project import MediaClip

    return MediaClip(
        id=cid,
        name=name,
        path=Path(path),
        duration=duration,
        resolution="1280x720",
        fps=25.0,
        format="mp4",
        size=5,
        imported_at=datetime.now(),
    )


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestPremiereLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="premiere_layout_"))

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

    def _dock(self, window, object_name):
        dock = window.findChild(QDockWidget, object_name)
        self.assertIsNotNone(dock, f"dock {object_name} missing")
        return dock

    # -- 3-top Editing layout ----------------------------------------------

    def test_editing_three_top_layout_and_separated_ec(self):
        from PySide6.QtCore import Qt

        window = self._window()
        try:
            self.assertEqual(window._active_workspace, "editing")
            source = self._dock(window, "source_monitor_dock")
            props = self._dock(window, "properties_dock")
            color = self._dock(window, "color_dock")
            media = self._dock(window, "media_bin_dock")
            export = self._dock(window, "export_dock")

            # Top row: Source (left) and Effect Controls (right) are
            # separate docks, both visible at once in Editing.
            self.assertEqual(window.dockWidgetArea(source), Qt.LeftDockWidgetArea)
            self.assertEqual(window.dockWidgetArea(props), Qt.RightDockWidgetArea)
            self.assertFalse(source.isHidden())
            self.assertFalse(props.isHidden())
            self.assertNotIn(props, window.tabifiedDockWidgets(source))
            self.assertNotIn(source, window.tabifiedDockWidgets(props))
            # Color/Export share the right tab group with EC but stay
            # hidden in Editing (UI polish pass). (Tab-group membership
            # is asserted at the end, after showing them: Qt reports
            # [] for hidden tab members.)
            self.assertTrue(color.isHidden())
            self.assertTrue(export.isHidden())

            # Bottom-left is the Media Bin, under the Source Monitor.
            self.assertEqual(window.dockWidgetArea(media), Qt.LeftDockWidgetArea)
            self.assertFalse(media.isHidden())
            self.assertLess(source.geometry().top(), media.geometry().top())
            # Program Monitor (central player) is visible between them.
            self.assertFalse(window._video_player.isHidden())
            # Right tab group intact once its members are shown.
            color.setVisible(True)
            export.setVisible(True)
            self.app.processEvents()
            self.assertIn(color, window.tabifiedDockWidgets(props))
            self.assertIn(export, window.tabifiedDockWidgets(color))
        finally:
            self._close(window)

    def test_color_preset_then_back_to_editing_restores_layout(self):
        window = self._window()
        try:
            props = self._dock(window, "properties_dock")
            color = self._dock(window, "color_dock")

            window.apply_workspace_preset("color")
            self.app.processEvents()
            self.assertFalse(color.isHidden())

            window.apply_workspace_preset("editing")
            self.app.processEvents()
            self.assertEqual(window._active_workspace, "editing")
            self.assertFalse(props.isHidden())
            self.assertTrue(color.isHidden())
            self.assertNotIn(
                props,
                window.tabifiedDockWidgets(
                    self._dock(window, "source_monitor_dock")
                ),
            )
        finally:
            self._close(window)

    # -- compact Source Monitor ---------------------------------------------

    def test_source_monitor_compact_controls_and_append_signal(self):
        from src.ui.panels.monitor import MonitorPanel

        panel = MonitorPanel(mode="source")
        try:
            # Redundant inner title labels are gone from view.
            self.assertTrue(panel._source_label.isHidden())
            self.assertTrue(panel._program_label.isHidden())
            # Compact mark/clear buttons replace the oversized bar.
            self.assertEqual(panel._set_in_btn.text(), "{")
            self.assertEqual(panel._set_in_btn.objectName(), "monitor-mark-in")
            self.assertEqual(panel._set_in_btn.width(), 36)
            self.assertEqual(panel._set_out_btn.text(), "}")
            self.assertEqual(panel._set_out_btn.objectName(), "monitor-mark-out")
            self.assertEqual(panel._append_btn.objectName(), "monitor-append-btn")

            seen = []
            panel.append_to_timeline_requested.connect(seen.append)
            panel._source_path = str(self.tmp / "clip.mp4")
            panel._append_btn.click()
            panel._source_path = None
            panel._append_btn.click()  # no source: must not emit
            self.assertEqual(seen, [str(self.tmp / "clip.mp4")])
        finally:
            panel.close()

    def test_source_append_handler_appends_matching_project_clip(self):
        window = self._window()
        try:
            path = self.tmp / "clip.mp4"
            path.write_bytes(b"fake")
            clip = _media_clip("m1", "clip.mp4", path)
            window._project.add_clip(clip)

            window._on_source_append_requested(str(path))
            self.app.processEvents()
            tracks = sorted(
                c["track_index"] for c in window._timeline_panel.snapshot().clips
            )
            self.assertEqual(tracks, [1, 2])

            window._on_source_append_requested(str(self.tmp / "nope.mp4"))
            self.assertIn(
                "not in the project Media Bin",
                window.statusBar().currentMessage(),
            )
        finally:
            self._close(window)

    # -- Media Bin icon duration badges -------------------------------------

    def test_icon_mode_duration_badge(self):
        from src.ui.panels.media_bin import MediaBinPanel

        panel = MediaBinPanel()
        panel.show()
        try:
            # The file must exist or the label gains an OFFLINE prefix.
            (self.tmp / "beach.mp4").write_bytes(b"x")
            clip = _media_clip("m1", "beach.mp4", self.tmp / "beach.mp4", duration=90.4)
            panel.set_clips([clip])
            panel._icon_view_btn.click()
            self.app.processEvents()
            lines = panel._clip_list.item(0).text().splitlines()
            self.assertEqual(lines[0], "beach.mp4")
            self.assertGreaterEqual(len(lines), 2)
            self.assertRegex(lines[1], r"^\d{2}:\d{2}:\d{2}$")
            self.assertEqual(lines[1], "00:01:30")
        finally:
            panel.close()

    # -- QSS zero parse warnings ---------------------------------------------

    def test_qss_zero_parse_warnings_layout(self):
        from PySide6.QtCore import qInstallMessageHandler

        messages = []
        window = None
        previous = qInstallMessageHandler(lambda m, c, msg: messages.append(msg))
        try:
            self.app.setStyleSheet(_expanded_sheet())
            window = self._window()
            self.app.processEvents()
        finally:
            qInstallMessageHandler(previous)
            self.app.setStyleSheet("")
            if window is not None:
                self._close(window)
        warnings = [m for m in messages if "Could not parse stylesheet" in m]
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
