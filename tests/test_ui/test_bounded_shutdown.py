"""Bounded shutdown tests with workers that never finish.

A fake QThread-like worker whose ``wait`` always reports "still running"
must not hang panel/engine shutdown: waits are capped (<= 3000 ms each),
``terminate()`` is attempted, and shutdown then returns promptly.
"""

import os
import time
import unittest

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


class _SignalStub:
    def disconnect(self, *args, **kwargs):
        return None


class FakeStuckThread:
    """Stands in for a QThread: wait() never reports completion."""

    def __init__(self):
        self.frame_ready = _SignalStub()
        self.job_finished = _SignalStub()
        self.cancelled = False
        self.terminated = False
        self.waits = []

    def cancel(self):
        self.cancelled = True

    def terminate(self):
        self.terminated = True

    def wait(self, ms):
        self.waits.append(ms)
        return False


class FakePool:
    def __init__(self):
        self.cleared = False
        self.waits = []

    def clear(self):
        self.cleared = True

    def waitForDone(self, ms):
        self.waits.append(ms)
        return True


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestBoundedShutdownWaits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_export_panel_shutdown_bounds_stuck_thread(self):
        from src.ui.panels.export_panel import ExportPanel

        panel = ExportPanel()
        thread = FakeStuckThread()
        panel._export_thread = thread
        started = time.monotonic()
        panel.shutdown()
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 1.0)
        self.assertTrue(thread.cancelled)
        self.assertTrue(thread.terminated)
        self.assertTrue(thread.waits)
        for ms in thread.waits:
            self.assertLessEqual(ms, 3000)

    def test_preview_engine_shutdown_bounds_stuck_workers(self):
        from src.ui.preview_engine import PreviewEngine

        engine = PreviewEngine()
        decode = FakeStuckThread()
        audio = FakeStuckThread()
        engine._worker = decode
        engine._audio_worker = audio
        started = time.monotonic()
        engine.shutdown()
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 1.0)
        for fake in (decode, audio):
            self.assertTrue(fake.cancelled)
            self.assertTrue(fake.terminated)
            self.assertTrue(fake.waits)
            for ms in fake.waits:
                self.assertLessEqual(ms, 3000)
        engine.deleteLater()

    def test_timeline_shutdown_bounds_pool_wait(self):
        from src.ui.panels.timeline import TimelinePanel

        panel = TimelinePanel.__new__(TimelinePanel)
        panel._asset_epoch = 0
        pool = FakePool()
        panel._asset_pool = pool
        panel._asset_pending = set()
        panel.shutdown()
        self.assertTrue(pool.cleared)
        self.assertEqual(pool.waits, [2000])
        self.assertLessEqual(pool.waits[0], 3000)


if __name__ == "__main__":
    unittest.main()
