"""Item 4 regression tests: batch proxy generation.

Toolbar/Ctrl+P Generate Proxy must create (or reuse) proxies for all
imported clips, not only the currently loaded source file. The Export
panel button stays scoped to its single input file.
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
class TestBatchProxy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="proxy_batch_"))
        from src.ui.main_window import MainWindow

        self.window = MainWindow(config={})
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window._dirty = False
        self.window.close()
        self.app.processEvents()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _add_clip(self, name: str, clip_id: str) -> Path:
        from src.app.project import MediaClip
        from src.core.proxy import proxy_path_for

        path = self.tmp / name
        path.write_bytes(b"fake-video")
        proxy = proxy_path_for(path)
        proxy.parent.mkdir(parents=True, exist_ok=True)
        proxy.write_bytes(b"existing-proxy")
        self.window._project.add_clip(
            MediaClip(
                id=clip_id,
                name=name,
                path=path,
                duration=1.0,
                resolution="160x120",
                fps=10.0,
                format="mp4",
                size=path.stat().st_size,
                imported_at=datetime.now(),
            )
        )
        return path

    def test_toolbar_generate_proxy_covers_all_imported_clips(self):
        self._add_clip("one.mp4", "m1")
        second = self._add_clip("two.mp4", "m2")
        # A duplicate import of the same file must not be proxied twice.
        self._add_clip("two.mp4", "m2dup")

        self.assertTrue(self.window.generate_proxy())
        self.app.processEvents()
        message = self.window.status_bar.currentMessage()
        self.assertIn("Proxies ready: 2/2", message)
        self.assertIn("2 already existed", message)
        # Explicit single-source call (Export panel button) still works.
        self.assertTrue(self.window.generate_proxy(str(second)))


if __name__ == "__main__":
    unittest.main()
