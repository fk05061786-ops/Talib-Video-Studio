"""4K import: V1+A1 placement, stream guards, background auto-proxy.

Scratch media only (generated/native fake files in a temp dir); original
user media is never modified or deleted.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

try:
    from PySide6.QtCore import QEventLoop, QThreadPool, QTimer
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


def _find_bin(name: str):
    found = shutil.which(name)
    if found:
        return found
    bundled = (
        Path(__file__).resolve().parents[2]
        / "dist" / "TalibVideoStudio" / "_internal" / "bin" / f"{name}.exe"
    )
    return str(bundled) if bundled.is_file() else None


FFMPEG = _find_bin("ffmpeg")
FFPROBE = _find_bin("ffprobe")
HAS_FFMPEG = bool(FFMPEG and FFPROBE)


def _make_hevc10_clip(path: Path) -> None:
    result = subprocess.run(
        [
            FFMPEG, "-y",
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=1",
            "-c:v", "libx265", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p10le",
            "-c:a", "aac", "-shortest", str(path),
        ],
        capture_output=True, text=True, check=False, timeout=300,
    )
    if result.returncode != 0:
        raise AssertionError((result.stderr or "")[-1200:])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class Test4KProxyImport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fourk_ui_"))
        from src.ui.main_window import MainWindow

        self.window = MainWindow(config={})
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window._dirty = False
        self.window.close()
        self.app.processEvents()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _clip(self, clip_id, name, **stream):
        from src.app.project import MediaClip

        path = self.tmp / name
        path.write_bytes(b"scratch")
        width = stream.pop("width", 3840)
        height = stream.pop("height", 2160)
        clip = MediaClip(
            id=clip_id, name=name, path=path, duration=2.0,
            resolution=f"{width}x{height}", fps=30.0, format="mp4",
            size=path.stat().st_size, imported_at=datetime.now(),
            width=width, height=height, **stream,
        )
        self.window._project.add_clip(clip)
        return clip

    def _track_indexes(self):
        clips = list(self.window._timeline_panel.snapshot().clips)
        return clips, sorted(int(c["track_index"]) for c in clips)

    def test_video_with_audio_lands_on_v1_and_a1(self):
        clip = self._clip(
            "m1", "hevc4k.mp4", has_video=True, has_audio=True,
            video_codec="hevc", pix_fmt="yuv420p10le")
        added = self.window._append_project_clips([clip])
        self.app.processEvents()
        clips, tracks = self._track_indexes()
        self.assertEqual(added, 2)
        # V1 is track 1, A1 is track 2 in the default layout.
        self.assertEqual(tracks, [1, 2])
        self.assertEqual(len(clips), 2)

    def test_audio_only_lands_only_on_a1(self):
        clip = self._clip("m2", "tone.m4a", has_video=False, has_audio=True)
        added = self.window._append_project_clips([clip])
        self.app.processEvents()
        _clips, tracks = self._track_indexes()
        self.assertEqual(added, 1)
        self.assertEqual(tracks, [2])

    def test_video_only_lands_only_on_v1(self):
        clip = self._clip("m3", "silent.mp4", has_video=True, has_audio=False)
        added = self.window._append_project_clips([clip])
        self.app.processEvents()
        _clips, tracks = self._track_indexes()
        self.assertEqual(added, 1)
        self.assertEqual(tracks, [1])

    def test_background_auto_proxy_worker_finishes(self):
        if not HAS_FFMPEG:
            self.skipTest("ffmpeg/ffprobe not available")
        encoders = subprocess.run(
            [FFMPEG, "-hide_banner", "-encoders"],
            capture_output=True, text=True, check=False, timeout=120,
        )
        if "libx265" not in (encoders.stdout or ""):
            self.skipTest("libx265 encoder not available")

        from src.core.media import get_media_info
        from src.ui.main_window import _AutoProxyWorker, _ProxySignals

        source = self.tmp / "scratch_hevc10.mp4"
        _make_hevc10_clip(source)
        info = get_media_info(str(source))
        self.assertEqual(info["video_codec"], "hevc")

        signals = _ProxySignals()
        results = []
        loop = QEventLoop()

        def _on_finished(src, proxy, ok, message):
            results.append((src, proxy, ok, message))
            loop.quit()

        signals.finished.connect(_on_finished)
        QTimer.singleShot(120_000, loop.quit)
        folder = self.tmp / "cache" / "proxies"
        worker = _AutoProxyWorker(
            str(source), info, signals, ffmpeg_bin=FFMPEG, folder=folder)
        pool = QThreadPool()
        pool.start(worker)
        loop.exec()
        pool.waitForDone(5000)

        self.assertEqual(len(results), 1, results)
        _src, proxy, ok, message = results[0]
        self.assertTrue(ok, message)
        self.assertTrue(Path(proxy).is_file())
        self.assertEqual(Path(proxy).parent, folder)
        # Source untouched by the background generation.
        self.assertTrue(source.is_file())
        self.assertEqual(get_media_info(str(source))["video_codec"], "hevc")

    def test_queue_auto_proxy_is_noop_for_clean_fhd(self):
        clip = self._clip(
            "m4", "clean.mp4", has_video=True, has_audio=True,
            video_codec="h264", pix_fmt="yuv420p", bit_rate=8_000_000,
            width=1920, height=2160 - 1080)
        # Clean 1920x1080 h264: never queued, never raises.
        self.assertFalse(self.window._queue_auto_proxy(clip))


if __name__ == "__main__":
    unittest.main()
