"""Motion/Transform, ripple delete and insert-at-playhead UI tests.

Covers the Effect Controls "Motion / Transform" group wiring, the
timeline ``update_clip`` transform keys (with undo/redo), same-track
ripple delete (Shift+Delete / context menu path), insert-at-playhead
shifting, the Source Monitor Insert button, and .tvs persistence of
the transform values.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


def _clip(cid, track, start, duration=1000):
    return {
        "id": cid,
        "name": f"{cid}.mp4",
        "path": "",
        "duration": duration,
        "in_point_ms": 0,
        "out_point_ms": duration,
        "speed": 1.0,
        "track_index": track,
        "start": start,
    }


def _starts(panel):
    return {
        str(d.get("id")): int(d.get("start", 0))
        for d in panel._item_data()
    }


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestMotionGroup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.panels.workspace import EffectControlsPanel

        self.panel = EffectControlsPanel()
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def test_set_clip_populates_and_checks_toggle(self):
        self.panel.set_clip(
            {
                "id": "c1",
                "name": "a.mp4",
                "start": 0,
                "duration": 2000,
                "scale": 1.5,
                "pos_x": 10,
                "pos_y": -5,
                "rotation": 30.0,
            }
        )
        self.assertTrue(self.panel._motion_toggle.isChecked())
        self.assertEqual(self.panel._motion_scale.value(), 150)
        self.assertEqual(self.panel._pos_x.value(), 10)
        self.assertEqual(self.panel._pos_y.value(), -5)
        self.assertAlmostEqual(self.panel._rotation.value(), 30.0)

    def test_apply_emits_transform_keys(self):
        self.panel.set_clip({"id": "c1", "name": "a.mp4", "start": 0,
                             "duration": 2000})
        self.panel._motion_toggle.setChecked(True)
        self.panel._motion_scale.setValue(200)
        self.panel._pos_x.setValue(40)
        self.panel._pos_y.setValue(-25)
        self.panel._rotation.setValue(45.0)
        seen = []
        self.panel.properties_changed.connect(seen.append)
        self.panel._apply()
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["scale"], 2.0)
        self.assertEqual(seen[0]["pos_x"], 40)
        self.assertEqual(seen[0]["pos_y"], -25)
        self.assertEqual(seen[0]["rotation"], 45.0)

    def test_toggle_off_emits_neutral(self):
        self.panel.set_clip(
            {"id": "c1", "name": "a.mp4", "start": 0, "duration": 2000,
             "scale": 2.0, "rotation": 15.0}
        )
        self.panel._motion_toggle.setChecked(False)
        seen = []
        self.panel.properties_changed.connect(seen.append)
        self.panel._apply()
        self.assertEqual(seen[0]["scale"], 1.0)
        self.assertEqual(seen[0]["pos_x"], 0)
        self.assertEqual(seen[0]["pos_y"], 0)
        self.assertEqual(seen[0]["rotation"], 0.0)

    def test_reset_button_restores_identity(self):
        self.panel._motion_toggle.setChecked(True)
        self.panel._motion_scale.setValue(250)
        self.panel._pos_x.setValue(99)
        self.panel._rotation.setValue(90.0)
        self.panel._motion_reset_btn.click()
        self.assertEqual(self.panel._motion_scale.value(), 100)
        self.assertEqual(self.panel._pos_x.value(), 0)
        self.assertEqual(self.panel._pos_y.value(), 0)
        self.assertAlmostEqual(self.panel._rotation.value(), 0.0)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestTimelineTransformAndRippleInsert(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.panels.timeline import TimelinePanel

        self.panel = TimelinePanel()
        self.panel.resize(1400, 500)
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def _add(self, cid, track, start, duration=1000):
        item = self.panel.add_clip_to_timeline(
            _clip(cid, track, start, duration), track, start
        )
        self.assertIsNotNone(item)
        return item

    # -- update_clip transform + undo ------------------------------------

    def test_update_clip_transform_and_undo(self):
        item = self._add("a", 1, 0)
        self.assertTrue(
            self.panel.update_clip(
                "a",
                {"scale": 2.0, "pos_x": 10, "pos_y": -5, "rotation": 33.0},
            )
        )
        self.assertEqual(item.clip_data["scale"], 2.0)
        self.assertEqual(item.clip_data["pos_x"], 10)
        self.assertEqual(item.clip_data["pos_y"], -5)
        self.assertEqual(item.clip_data["rotation"], 33.0)

        # Undo rebuilds clip items, so re-find before asserting.
        self.assertTrue(self.panel.undo())
        restored = self.panel._find_item("a")
        self.assertIsNotNone(restored)
        self.assertNotIn("scale", restored.clip_data)

        self.assertTrue(self.panel.redo())
        redone = self.panel._find_item("a")
        self.assertIsNotNone(redone)
        self.assertEqual(redone.clip_data["scale"], 2.0)

    def test_update_clip_transform_clamps(self):
        item = self._add("a", 1, 0)
        self.assertTrue(
            self.panel.update_clip("a", {"scale": 99.0, "rotation": 720.0})
        )
        self.assertEqual(item.clip_data["scale"], 4.0)
        self.assertEqual(item.clip_data["rotation"], 360.0)

    # -- ripple delete ----------------------------------------------------

    def test_ripple_delete_shifts_same_track_only(self):
        self._add("a", 1, 0)
        mid = self._add("b", 1, 1000)
        self._add("c", 1, 2000)
        self._add("x", 2, 0)
        self._add("y", 2, 1000, duration=2000)

        mid.setSelected(True)
        self.assertTrue(self.panel.delete_selected(ripple=True))

        starts = _starts(self.panel)
        self.assertNotIn("b", starts)
        self.assertEqual(starts["c"], 1000)  # pulled left on same track
        self.assertEqual(starts["y"], 1000)  # audio track untouched
        self.assertEqual(starts["a"], 0)

        self.assertTrue(self.panel.undo())
        starts = _starts(self.panel)
        self.assertEqual(starts["b"], 1000)
        self.assertEqual(starts["c"], 2000)

    def test_plain_delete_leaves_gap(self):
        self._add("a", 1, 0)
        mid = self._add("b", 1, 1000)
        self._add("c", 1, 2000)
        mid.setSelected(True)
        self.assertTrue(self.panel.delete_selected(ripple=False))
        self.assertEqual(_starts(self.panel)["c"], 2000)

    # -- insert at playhead ----------------------------------------------

    def test_insert_splits_and_shifts(self):
        self._add("a", 1, 0, duration=3000)
        entry = _clip("ins", 1, 0, duration=1000)
        added = self.panel.insert_clips_at_playhead([(entry, 1)], 1500)
        self.assertEqual(added, 1)

        by_start = sorted(
            (int(d.get("start", 0)), str(d.get("id")))
            for d in self.panel._item_data()
        )
        self.assertEqual(len(by_start), 3)
        self.assertEqual(by_start[0], (0, by_start[0][1]))
        self.assertEqual(by_start[1], (1500, "ins"))
        self.assertEqual(by_start[2][0], 2500)

        first = next(
            d for d in self.panel._item_data()
            if int(d.get("start", 0)) == 0
        )
        self.assertEqual(first["duration"], 1500)

        self.assertTrue(self.panel.undo())
        remaining = self.panel._item_data()
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["duration"], 3000)

    def test_insert_at_start_and_end(self):
        self._add("a", 1, 0, duration=1000)
        added = self.panel.insert_clips_at_playhead(
            [(_clip("head", 1, 0, duration=500), 1)], 0
        )
        self.assertEqual(added, 1)
        starts = _starts(self.panel)
        self.assertEqual(starts["head"], 0)
        self.assertEqual(starts["a"], 500)

        added = self.panel.insert_clips_at_playhead(
            [(_clip("tail", 1, 0, duration=250), 1)], 1500
        )
        self.assertEqual(added, 1)
        self.assertEqual(_starts(self.panel)["tail"], 1500)

    def test_insert_video_and_audio_entries(self):
        self._add("a", 1, 0, duration=2000)
        self._add("x", 2, 0, duration=2000)
        entries = [
            (_clip("insv", 1, 0, duration=800), 1),
            (_clip("insa", 2, 0, duration=800), 2),
        ]
        added = self.panel.insert_clips_at_playhead(entries, 1000)
        self.assertEqual(added, 2)
        starts = _starts(self.panel)
        self.assertEqual(starts["insv"], 1000)
        self.assertEqual(starts["insa"], 1000)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestSourceInsertButton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.panels.monitor import MonitorPanel

        self.panel = MonitorPanel(mode="source")
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def test_insert_button_emits_source_path(self):
        self.assertIsNotNone(
            self.panel.findChild(type(self.panel._insert_btn), "monitor-insert-btn")
        )
        seen = []
        self.panel.insert_at_playhead_requested.connect(seen.append)
        self.panel._insert_btn.click()
        self.assertEqual(seen, [])  # no source loaded yet
        self.panel._source_path = "C:/media/clip.mp4"
        self.panel._insert_btn.click()
        self.assertEqual(seen, ["C:/media/clip.mp4"])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "ffmpeg/ffprobe not on PATH",
)
class TestInsertViaMainWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])
        # Plain mkdtemp (no TemporaryDirectory finalizer): the Program
        # player may keep the scratch clip locked on Windows at exit.
        cls._dir = Path(tempfile.mkdtemp(prefix="talib_transform_"))
        cls.media = cls._dir / "clip.mp4"
        subprocess.run(
            [
                shutil.which("ffmpeg"), "-y", "-v", "error",
                "-f", "lavfi", "-i",
                "testsrc=duration=2:size=320x240:rate=30",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                "-shortest", "-c:v", "libx264", "-c:a", "aac",
                str(cls.media),
            ],
            check=True,
            capture_output=True,
        )

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._dir, ignore_errors=True)

    def setUp(self):
        from src.ui.main_window import MainWindow

        self.window = MainWindow(config={})
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window._dirty = False
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_insert_uses_monitor_marks(self):
        self.window._import_single_file(self.media)
        self.app.processEvents()
        panel = self.window._timeline_panel
        before = panel._item_data()
        self.assertEqual(len(before), 2)  # V + A companions

        monitor = self.window._monitor_panel
        monitor._in_point = 500
        monitor._out_point = 1500
        panel.set_playhead(0)
        self.window._on_source_insert_requested(str(self.media))

        after = panel._item_data()
        self.assertEqual(len(after), 4)
        inserted = [
            d for d in after if int(d.get("in_point_ms", 0)) == 500
        ]
        self.assertEqual(len(inserted), 2)
        for data in inserted:
            self.assertEqual(int(data.get("start", 0)), 0)
            self.assertEqual(int(data.get("duration", 0)), 1000)
        originals = [
            d for d in after if int(d.get("in_point_ms", 0)) == 0
        ]
        for data in originals:
            self.assertEqual(int(data.get("start", 0)), 1000)

    def test_transform_persists_in_tvs(self):
        from src.core.project_file import load_project

        self.window._import_single_file(self.media)
        self.app.processEvents()
        panel = self.window._timeline_panel
        first = panel._item_data()[0]
        self.assertTrue(
            panel.update_clip(
                str(first["id"]),
                {"scale": 1.75, "pos_x": 25, "pos_y": -10,
                 "rotation": -20.0},
            )
        )
        target = self._dir / "transform_test.tvs"
        self.assertTrue(self.window._write_project(target, update_path=True))

        loaded, info = load_project(target)
        self.assertIsNotNone(loaded, info)
        restored = next(
            c for c in loaded.timeline.clips if c.get("id") == first["id"]
        )
        self.assertEqual(restored.get("scale"), 1.75)
        self.assertEqual(restored.get("pos_x"), 25)
        self.assertEqual(restored.get("pos_y"), -10)
        self.assertEqual(restored.get("rotation"), -20.0)


if __name__ == "__main__":
    unittest.main()
