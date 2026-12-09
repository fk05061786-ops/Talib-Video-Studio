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


if __name__ == "__main__":
    unittest.main()
