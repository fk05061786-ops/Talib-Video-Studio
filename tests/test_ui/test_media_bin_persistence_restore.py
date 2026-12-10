"""Step 1 UI tests: persisted media_bin restore (and legacy fallback).

A project saved with bin clips — including a bin-only clip never placed on
the timeline and a clip whose file is missing — must reopen with every clip
still in the bin, in order, with bins/display names intact. A pre-Step-1
``.tvs`` (timeline clips only, no ``media_bin``) must still reconstruct its
bin from the timeline exactly as before.
"""

import os
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestMediaBinPersistenceRestore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="media_bin_step1_"))
        (self.tmp / "exists.mp4").write_bytes(b"fake-video")
        (self.tmp / "also.mp4").write_bytes(b"fake-video-2")
        # gone.mp4 deliberately never created: a missing/offline clip.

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

    def test_persisted_bins_clips_and_missing_clip_survive_reopen(self):
        from src.app.project import MediaClip

        first = self._window()
        try:
            wedding = first._project.add_bin("Wedding")
            first._project.media_clips = [
                MediaClip(
                    id="m1",
                    name="exists.mp4",
                    path=self.tmp / "exists.mp4",
                    duration=4.5,
                    resolution="1920x1080",
                    fps=30.0,
                    format="mp4",
                    size=10,
                    imported_at=datetime(2026, 12, 1, 9, 0, 0),
                    display_name="Opening",
                    bin_id=wedding.id,
                ),
                MediaClip(
                    id="m2",
                    name="gone.mp4",
                    path=self.tmp / "gone.mp4",
                    duration=2.25,
                    resolution="1280x720",
                    fps=25.0,
                    format="mp4",
                    size=0,
                    imported_at=datetime(2026, 12, 1, 9, 5, 0),
                    bin_id=wedding.id,
                ),
                MediaClip(
                    id="m3",
                    name="also.mp4",
                    path=self.tmp / "also.mp4",
                    duration=7.0,
                    resolution="1920x1080",
                    fps=30.0,
                    format="mp4",
                    size=12,
                    imported_at=datetime(2026, 12, 1, 9, 10, 0),
                ),
            ]
            target = self._save(first, "panel.tvs")
        finally:
            self._close(first)

        second = self._window()
        try:
            self._restore(second, target)
            clips = second._project.media_clips
            # Order + identities preserved; the missing clip is NOT dropped.
            self.assertEqual([c.id for c in clips], ["m1", "m2", "m3"])
            self.assertEqual(clips[0].label, "Opening")
            self.assertEqual(clips[0].bin_id, clips[1].bin_id)
            self.assertIsNotNone(clips[0].bin_id)
            self.assertIsNone(clips[2].bin_id)
            self.assertEqual(clips[1].duration, 2.25)
            self.assertFalse(clips[1].path.is_file())
            self.assertEqual(
                [b.name for b in second._project.bins], ["Wedding"]
            )
            # The panel itself lists all three clips.
            self.assertEqual(second._media_bin_panel._clip_list.count(), 3)
            # Re-saving the reopened project keeps the missing clip too.
            from src.core.project_file import serialize_project

            payload = serialize_project(second._build_document())
            self.assertEqual(
                [c["id"] for c in payload["media_bin"]["clips"]],
                ["m1", "m2", "m3"],
            )
        finally:
            self._close(second)

    def test_legacy_tvs_without_media_bin_reconstructs_from_timeline(self):
        from src.core.project_file import ProjectDocument, save_project
        from src.core.undo import TimelineState

        document = ProjectDocument(
            name="Legacy",
            timeline=TimelineState(
                clips=[
                    {
                        "id": "v1",
                        "name": "exists.mp4",
                        "path": str(self.tmp / "exists.mp4"),
                        "start": 0,
                        "duration": 2000,
                        "source_duration_ms": 4500,
                    },
                    {
                        "id": "v2",
                        "name": "gone.mp4",
                        "path": str(self.tmp / "gone.mp4"),
                        "start": 2000,
                        "duration": 1000,
                        "source_duration_ms": 2250,
                    },
                ]
            ),
        )
        target = self.tmp / "legacy.tvs"
        ok, msg = save_project(target, document)
        self.assertTrue(ok, msg)

        window = self._window()
        try:
            self._restore(window, target)
            # Legacy behavior unchanged: existing timeline media appears in
            # the bin (segment duration), missing timeline media does not.
            self.assertEqual([c.id for c in window._project.media_clips], ["v1"])
            self.assertEqual(window._project.media_clips[0].duration, 2.0)
            self.assertEqual(window._project.bins, [])
        finally:
            self._close(window)


    def test_bins_crud_move_and_delete_survive_reopen(self):
        from src.app.project import MediaClip

        first = self._window()
        try:
            first._project.media_clips = [
                MediaClip(
                    id="m1", name="exists.mp4", path=self.tmp / "exists.mp4",
                    duration=4.5, resolution="1920x1080", fps=30.0,
                    format="mp4", size=10,
                    imported_at=datetime(2026, 12, 1, 9, 0, 0),
                ),
                MediaClip(
                    id="m2", name="also.mp4", path=self.tmp / "also.mp4",
                    duration=2.0, resolution="1920x1080", fps=30.0,
                    format="mp4", size=12,
                    imported_at=datetime(2026, 12, 1, 9, 5, 0),
                ),
            ]
            panel = first._media_bin_panel
            panel.set_clips(first._project.media_clips)

            # Create + move via the panel signals MainWindow handles.
            panel.bin_created.emit("Wedding")
            self.app.processEvents()
            self.assertEqual([b.name for b in first._project.bins], ["Wedding"])
            wedding_id = first._project.bins[0].id
            self.assertEqual(
                panel._bin_buttons[wedding_id].text(), "Wedding (0)"
            )

            panel.move_clips_requested.emit(["m1"], wedding_id)
            self.app.processEvents()
            self.assertEqual(first._project.media_clips[0].bin_id, wedding_id)
            self.assertEqual(
                panel._bin_buttons[wedding_id].text(), "Wedding (1)"
            )
            self.assertEqual(panel._unsorted_bin_btn.text(), "Unsorted (1)")

            panel.rename_bin_requested.emit(wedding_id, "Vows")
            self.app.processEvents()
            self.assertEqual(first._project.bins[0].name, "Vows")
            self.assertEqual(panel._bin_buttons[wedding_id].text(), "Vows (1)")

            target = self._save(first, "bins.tvs")
        finally:
            self._close(first)

        second = self._window()
        try:
            self._restore(second, target)
            panel = second._media_bin_panel
            self.assertEqual([b.name for b in second._project.bins], ["Vows"])
            self.assertEqual(second._project.media_clips[0].bin_id, wedding_id)
            self.assertIsNone(second._project.media_clips[1].bin_id)
            self.assertEqual(
                panel._bin_buttons[wedding_id].text(), "Vows (1)"
            )
            # Filter by the reopened bin shows only its clip.
            panel._bin_buttons[wedding_id].click()
            self.app.processEvents()
            self.assertEqual(panel._clip_list.count(), 1)

            # Delete: clips fall back to Unsorted, nothing is lost, and the
            # active-bin filter falls back to All Clips.
            panel.delete_bin_requested.emit(wedding_id)
            self.app.processEvents()
            self.assertEqual(second._project.bins, [])
            self.assertEqual(len(second._project.media_clips), 2)
            self.assertTrue(
                all(c.bin_id is None for c in second._project.media_clips)
            )
            self.assertEqual(panel._unsorted_bin_btn.text(), "Unsorted (2)")
            self.assertEqual(panel._clip_list.count(), 2)
        finally:
            self._close(second)

    # -- Step 4: bulk remove (D4) + proxy passthrough -----------------------

    def _window_with_clips(self):
        from datetime import datetime

        from src.app.project import MediaClip

        window = self._window()
        clips = [
            MediaClip(
                id="m1", name="exists.mp4", path=self.tmp / "exists.mp4",
                duration=4.5, resolution="1920x1080", fps=30.0, format="mp4",
                size=10, imported_at=datetime(2026, 12, 1, 9, 0, 0),
            ),
            MediaClip(
                id="m2", name="also.mp4", path=self.tmp / "also.mp4",
                duration=7.0, resolution="1920x1080", fps=30.0, format="mp4",
                size=12, imported_at=datetime(2026, 12, 1, 9, 5, 0),
            ),
        ]
        # Copy: remove_clip mutates the project list; the test keeps its own.
        window._project.media_clips = list(clips)
        window._media_bin_panel.set_clips(clips)
        window._timeline_panel.add_clip_to_timeline(
            {
                "id": "tl_m1",
                "name": clips[0].name,
                "path": str(clips[0].path),
                "duration": 2000,
                "source_duration_ms": 2000,
                "in_point_ms": 0,
                "out_point_ms": 2000,
                "speed": 1.0,
            },
            1,
            0,
        )
        self.app.processEvents()
        return window, clips

    def _timeline_paths(self, window):
        return {
            str(item.get("path", ""))
            for item in window._timeline_panel.snapshot().clips
        }

    def test_remove_clips_bin_only_keeps_timeline_refs(self):
        from unittest.mock import patch

        window, clips = self._window_with_clips()
        try:
            with patch.object(
                window, "_confirm_remove_clips", return_value="bin"
            ) as confirm:
                window._media_bin_panel.remove_clips_requested.emit(["m1"])
            self.app.processEvents()
            confirm.assert_called_once()
            self.assertEqual(confirm.call_args.args[1], 1)
            self.assertEqual(
                [c.id for c in window._project.media_clips], ["m2"]
            )
            self.assertEqual(window._media_bin_panel._clip_list.count(), 1)
            self.assertIn(str(clips[0].path), self._timeline_paths(window))
            self.assertTrue(window._dirty)
        finally:
            self._close(window)

    def test_remove_clips_everywhere_drops_timeline_refs(self):
        from unittest.mock import patch

        window, clips = self._window_with_clips()
        try:
            with patch.object(
                window, "_confirm_remove_clips", return_value="all"
            ):
                window._media_bin_panel.remove_clips_requested.emit(["m1", "m2"])
            self.app.processEvents()
            self.assertEqual(window._project.media_clips, [])
            self.assertNotIn(str(clips[0].path), self._timeline_paths(window))
            self.assertTrue(window._timeline_panel.can_undo())
        finally:
            self._close(window)

    def test_remove_clips_cancel_changes_nothing(self):
        from unittest.mock import patch

        window, clips = self._window_with_clips()
        try:
            with patch.object(
                window, "_confirm_remove_clips", return_value="cancel"
            ):
                window._media_bin_panel.remove_clips_requested.emit(["m1"])
            self.app.processEvents()
            self.assertEqual(
                [c.id for c in window._project.media_clips], ["m1", "m2"]
            )
            self.assertIn(str(clips[0].path), self._timeline_paths(window))
        finally:
            self._close(window)

    def test_proxy_request_passthrough_skips_offline(self):
        from unittest.mock import Mock, patch

        window, clips = self._window_with_clips()
        try:
            manager = Mock()
            manager.path_for.side_effect = (
                lambda p: Path(str(p) + ".proxy.mp4")
            )
            manager.ensure_all.return_value = (["ok1", "ok2"], [])
            manager.ensure.return_value = (True, "ok")
            window._proxy_manager = manager
            with patch.object(
                window._ffmpeg_manager, "validate", return_value=None
            ):
                window._media_bin_panel.proxy_clips_requested.emit(
                    [
                        str(clips[0].path),
                        str(clips[1].path),
                        str(self.tmp / "gone.mp4"),
                    ]
                )
                self.app.processEvents()
                manager.ensure_all.assert_called_once()
                self.assertEqual(
                    manager.ensure_all.call_args.args[0],
                    [str(clips[0].path), str(clips[1].path)],
                )
                self.assertIn(
                    "1 offline skipped", window.status_bar.currentMessage()
                )
                manager.ensure_all.reset_mock()
                window._media_bin_panel.proxy_clips_requested.emit(
                    [str(clips[0].path)]
                )
                self.app.processEvents()
                manager.ensure.assert_called_once_with(str(clips[0].path))
        finally:
            self._close(window)


    def test_rename_clip_sets_display_name_only(self):
        window, clips = self._window_with_clips()
        try:
            window._media_bin_panel.rename_clip_requested.emit(
                "m1", "Opening Sunset"
            )
            self.app.processEvents()
            clip = window._project.get_clip("m1")
            self.assertEqual(clip.display_name, "Opening Sunset")
            self.assertEqual(clip.name, "exists.mp4")
            self.assertTrue((self.tmp / "exists.mp4").is_file())
            self.assertTrue(window._dirty)
            texts = [
                window._media_bin_panel._clip_list.item(row).text()
                for row in range(window._media_bin_panel._clip_list.count())
            ]
            self.assertTrue(any(t.startswith("Opening Sunset") for t in texts))

            # An empty display name clears back to the file name.
            window._media_bin_panel.rename_clip_requested.emit("m1", "")
            self.app.processEvents()
            self.assertEqual(window._project.get_clip("m1").label, "exists.mp4")
        finally:
            self._close(window)

    def test_reveal_clip_requested_opens_explorer(self):
        from unittest.mock import patch

        import src.ui.main_window as mw_module

        window, clips = self._window_with_clips()
        calls = []

        class FakeSubprocess:
            @staticmethod
            def Popen(args, **kwargs):
                calls.append(list(args))

        try:
            with patch.object(mw_module, "subprocess", FakeSubprocess):
                window._media_bin_panel.reveal_clip_requested.emit(
                    str(clips[0].path)
                )
                self.app.processEvents()
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0][0], "explorer")
                self.assertTrue(calls[0][1].startswith("/select,"))
                self.assertIn("exists.mp4", calls[0][1])

                window._media_bin_panel.reveal_clip_requested.emit(
                    str(self.tmp / "gone.mp4")
                )
                self.app.processEvents()
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[1][0], "explorer")
                self.assertEqual(calls[1][1], str(self.tmp))
        finally:
            self._close(window)


    def test_import_files_dedupes_and_uses_active_bin(self):
        from unittest.mock import patch

        import src.ui.main_window as mw_module
        from src.app.project import Bin

        window, clips = self._window_with_clips()
        try:
            window._media_bin_panel.set_bins([Bin(id="bin1", name="Wedding")])
            window._media_bin_panel._bin_buttons["bin1"].click()
            self.app.processEvents()
            self.assertEqual(window._media_bin_panel.active_bin_id(), "bin1")

            new_path = self.tmp / "new.mp4"
            new_path.write_bytes(b"x")
            info = {
                "duration": 2.0,
                "resolution": "1280x720",
                "fps": 25.0,
                "format": "mp4",
                "size": 5,
            }
            before = window._timeline_panel.snapshot().clips
            with patch.object(
                mw_module, "get_media_info", return_value=dict(info)
            ):
                result = window.import_files(
                    [str(clips[0].path), str(new_path), str(new_path)]
                )
            self.app.processEvents()
            self.assertEqual(result, (1, 2, 0))
            imported = window._project.media_clips[-1]
            self.assertEqual(imported.name, "new.mp4")
            self.assertEqual(imported.bin_id, "bin1")
            self.assertEqual(window._timeline_panel.snapshot().clips, before)
            self.assertIn(
                "Imported 1, skipped 2 (already in project), failed 0",
                window.status_bar.currentMessage(),
            )
        finally:
            self._close(window)

    def test_import_files_counts_probe_failures(self):
        from unittest.mock import patch

        import src.ui.main_window as mw_module

        window, clips = self._window_with_clips()
        try:
            bad = self.tmp / "bad.mp4"
            bad.write_bytes(b"x")
            before = list(window._project.media_clips)
            with patch.object(
                mw_module, "get_media_info", return_value={"duration": 0.0}
            ):
                result = window.import_files([str(bad)])
            self.assertEqual(result, (0, 0, 1))
            self.assertEqual(window._project.media_clips, before)
            self.assertIn(
                "Imported 0, skipped 0 (already in project), failed 1",
                window.status_bar.currentMessage(),
            )
        finally:
            self._close(window)

    def test_handle_import_files_single_uses_single_flow(self):
        from unittest.mock import patch

        import src.ui.main_window as mw_module

        window, clips = self._window_with_clips()
        try:
            single = self.tmp / "single.mp4"
            single.write_bytes(b"x")
            info = {
                "duration": 2.0,
                "resolution": "1280x720",
                "fps": 25.0,
                "format": "mp4",
                "size": 5,
            }
            before = window._timeline_panel.snapshot().clips
            with patch.object(
                mw_module, "show_import_files_dialog", return_value=[single]
            ), patch.object(
                mw_module, "get_media_info", return_value=dict(info)
            ), patch.object(
                window._video_player, "load_media", return_value=None
            ):
                window.handle_import_files()
                # Single import now probes on a pool worker; pump inside
                # the patch context until the GUI-thread finish lands.
                import time as _time

                deadline = _time.monotonic() + 10
                while window._import_pending and _time.monotonic() < deadline:
                    self.app.processEvents()
                    _time.sleep(0.02)
            self.app.processEvents()
            after = window._timeline_panel.snapshot().clips
            self.assertEqual(len(after), len(before) + 2)
            self.assertIn(
                "single.mp4",
                [c.name for c in window._project.media_clips],
            )
        finally:
            self._close(window)


if __name__ == "__main__":
    unittest.main()
