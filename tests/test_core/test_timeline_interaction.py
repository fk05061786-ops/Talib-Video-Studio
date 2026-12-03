"""Phase 3B: timeline interaction, seeking, assets and persistence tests."""

import json
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

try:  # real Qt needs no stub
    import PySide6.QtCore  # noqa: F401

    _NEED_QT_STUB = False
except ImportError:
    _NEED_QT_STUB = True

if _NEED_QT_STUB and "PySide6.QtCore" not in sys.modules:
    qt_core = types.ModuleType("PySide6.QtCore")

    class _QThread:
        def __init__(self, parent=None):
            pass

    class _Signal:
        def __init__(self, *args, **kwargs):
            pass

        def connect(self, *args, **kwargs):
            pass

        def emit(self, *args, **kwargs):
            pass

    qt_core.QThread = _QThread
    qt_core.Signal = _Signal
    qt_package = types.ModuleType("PySide6")
    qt_package.QtCore = qt_core
    sys.modules["PySide6"] = qt_package
    sys.modules["PySide6.QtCore"] = qt_core

from src.core.media_cache import MediaAssetCache, cache_key, probe_duration
from src.core.project_file import ProjectDocument, load_project, save_project
from src.core.shortcuts import SHORTCUTS, resolve_shortcut
from src.core.timeline_ops import (
    frame_from_ms,
    ms_from_frame,
    quantize_to_frame,
    resolve_move,
    resolve_trim,
    snap_to_frame,
    visible_time_range,
    zoom_around,
)
from src.core.undo import TimelineState

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"


class TestFrameAccuracy(unittest.TestCase):
    def test_frame_round_trip(self):
        self.assertEqual(frame_from_ms(1000, 30), 30)
        self.assertEqual(ms_from_frame(30, 30), 1000)
        self.assertEqual(frame_from_ms(1001, 30), 30)
        self.assertEqual(frame_from_ms(1017, 30), 31)

    def test_quantize_and_threshold(self):
        self.assertEqual(quantize_to_frame(1010, 30), 1000)
        self.assertEqual(quantize_to_frame(0, 24), 0)
        self.assertEqual(snap_to_frame(1010, 30, threshold_ms=5), 1010)
        self.assertEqual(snap_to_frame(1010, 30, threshold_ms=40), 1000)

    def test_non_integer_frame_rate(self):
        frame_ms = 1000 * 1001 / 30000
        self.assertAlmostEqual(
            ms_from_frame(frame_from_ms(2000, 30000 / 1001), 30000 / 1001),
            2000,
            delta=2,
        )

    def test_snap_edits_to_frame_grid(self):
        clips = [{"id": "b", "start": 2000, "duration": 1000, "track_index": 0}]
        result = resolve_move(1010, 1000, 0, clips, [0, 1000], 40)
        self.assertEqual(quantize_to_frame(result, 30), 1000)
        self.assertIsNone(resolve_move(1500, 1000, 0, clips, [], 0))
        trimmed = resolve_trim(0, 2000, "end", 1015, 0, [], [2000], 40)
        self.assertLessEqual(abs(quantize_to_frame(trimmed[1], 30) - trimmed[1]), 16)


class TestZoomAndScroll(unittest.TestCase):
    def test_zoom_keeps_cursor_anchor(self):
        center = 5000.0
        scale = 0.1
        new_scale, left_ms = zoom_around(center, scale, 2.0, 0.05, 5.0)
        self.assertAlmostEqual(new_scale, 0.2)
        self.assertAlmostEqual((center - left_ms) * new_scale, center * scale, places=3)

    def test_zoom_is_bounded(self):
        scale, _ = zoom_around(0, 4.0, 10.0, 0.1, 5.0)
        self.assertEqual(scale, 5.0)
        scale, _ = zoom_around(0, 0.1, 0.01, 0.1, 5.0)
        self.assertEqual(scale, 0.1)

    def test_visible_range_with_margin(self):
        start, end = visible_time_range(4000, 1000, 0.1, margin_px=100)
        self.assertEqual(start, 3000)
        self.assertEqual(end, 15000)
        self.assertEqual(visible_time_range(100, 100, 0), (100, 100))


class TestShortcuts(unittest.TestCase):
    def test_new_nle_shortcuts_resolve(self):
        expected = {
            "Ctrl+=": "zoom_in",
            "Ctrl+-": "zoom_out",
            "Ctrl+0": "zoom_fit",
            "Home": "go_start",
            "End": "go_end",
            "Ctrl+A": "select_all",
            "N": "toggle_snap",
            "Shift+H": "toggle_track_visibility",
        }
        for sequence, action_id in expected.items():
            self.assertEqual(resolve_shortcut(sequence).action_id, action_id)

    def test_shortcut_keys_unique(self):
        keys = [action.key for action in SHORTCUTS]
        self.assertEqual(len(keys), len(set(keys)))

    def test_all_shortcuts_have_handlers(self):
        main_window = (
            Path(__file__).resolve().parents[2] / "src" / "ui" / "main_window.py"
        )
        source = main_window.read_text(encoding="utf-8")
        for action in SHORTCUTS:
            self.assertIn(f'"{action.action_id}":', source)


class TestPersistence(unittest.TestCase):
    def test_hidden_tracks_survive_snapshot_copy(self):
        state = TimelineState(hidden_tracks=[2], locked_tracks=[0])
        restored = state.copy()
        self.assertEqual(restored.hidden_tracks, [2])
        self.assertEqual(restored.locked_tracks, [0])
        restored.hidden_tracks.append(3)
        self.assertEqual(state.hidden_tracks, [2])

    def test_hidden_tracks_and_view_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "phase3b.tvs"
            document = ProjectDocument(
                name="Phase3B",
                timeline=TimelineState(
                    clips=[
                        {
                            "id": "v1", "name": "a.mp4", "path": "a.mp4",
                            "start": 0, "duration": 1000, "track_index": 1,
                        }
                    ],
                    muted_tracks=[2],
                    locked_tracks=[0],
                    hidden_tracks=[3],
                ),
                playhead_ms=500,
                export_settings={"fps": 30, "resolution": "1280x720"},
                view={"zoom": 1.75, "scroll_x": 420},
            )
            ok, message = save_project(target, document)
            self.assertTrue(ok, message)
            loaded, info = load_project(target)
            self.assertIsNotNone(loaded, info)
            self.assertEqual(loaded.timeline.hidden_tracks, [3])
            self.assertEqual(loaded.view["zoom"], 1.75)
            self.assertEqual(loaded.view["scroll_x"], 420)

    def test_older_projects_without_new_fields_load(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "legacy.tvs"
            target.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "name": "Legacy",
                        "timeline": {"clips": [], "muted_tracks": [], "locked_tracks": []},
                        "playhead_ms": 0,
                    }
                ),
                encoding="utf-8",
            )
            loaded, info = load_project(target)
            self.assertIsNotNone(loaded, info)
            self.assertEqual(loaded.timeline.hidden_tracks, [])
            self.assertEqual(loaded.view, {})


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg/ffprobe not installed on PATH")
class TestMediaAssets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.source = cls.root / "sample.mp4"
        subprocess.run(
            [
                FFMPEG, "-y", "-f", "lavfi",
                "-i", "testsrc=duration=2:size=160x120:rate=10",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest", str(cls.source),
            ],
            capture_output=True,
            check=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def cache(self):
        return MediaAssetCache(
            folder=self.root / "cache", ffmpeg_bin=FFMPEG,
            ffprobe_bin=shutil.which("ffprobe") or "ffprobe",
        )

    def test_probe_duration(self):
        duration = probe_duration(
            self.source, shutil.which("ffprobe") or "ffprobe"
        )
        self.assertAlmostEqual(duration, 2.0, delta=0.1)

    def test_thumbnails_are_real_frames_and_cached(self):
        cache = self.cache()
        images = cache.thumbnails(self.source, count=3, width=96, height=54)
        self.assertEqual(len(images), 3)
        for image in images:
            self.assertGreater(image.stat().st_size, 100)
            self.assertEqual(image.suffix, ".jpg")
        again = cache.thumbnails(self.source, count=3, width=96, height=54)
        self.assertEqual(images, again)

    def test_waveform_is_cached(self):
        cache = self.cache()
        peaks = cache.waveform(self.source, bucket_count=32)
        self.assertEqual(len(peaks), 32)
        self.assertTrue(any(peak > 0 for peak in peaks))
        self.assertEqual(cache.waveform(self.source, bucket_count=32), peaks)

    def test_missing_media_returns_empty(self):
        cache = self.cache()
        self.assertEqual(cache.thumbnails(self.root / "missing.mp4"), [])
        self.assertEqual(cache.waveform(self.root / "missing.mp4"), [])

    def test_cache_key_includes_parameters(self):
        self.assertNotEqual(
            cache_key("clip.mp4", 100, 30), cache_key("clip.mp4", 200, 30)
        )


if __name__ == "__main__":
    unittest.main()
