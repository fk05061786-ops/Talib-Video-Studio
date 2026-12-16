"""B2 regression tests: timeline preview must honour proxy media.

The PreviewEngine state provider (`MainWindow._sequence_export_data`)
used to pass clip paths through untouched, so "Use Proxy Media" only
sped up export while 4K preview seeks kept decoding the original
files. When proxies are enabled and a proxy file exists, the clips
handed to the preview engine must point at the proxy instead.
"""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestPreviewProxyPath(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.main_window import MainWindow

        self.window = MainWindow(config={})
        self.window.show()
        self.app.processEvents()
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.source = root / "clip4k.mp4"
        self.source.write_bytes(b"fake")
        self.proxy = self.window._proxy_manager.path_for(self.source)
        self.proxy.parent.mkdir(parents=True, exist_ok=True)

        def snapshot():
            return SimpleNamespace(
                clips=[
                    {
                        "id": "v1",
                        "path": str(self.source),
                        "start": 0,
                        "duration": 10000,
                    }
                ],
                transitions=[],
                muted_tracks=[],
                solo_tracks=[],
            )

        self.window._timeline_panel.snapshot = snapshot

    def tearDown(self):
        self._tmp.cleanup()
        self.window._dirty = False
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def _preview_clip_path(self):
        data = self.window._sequence_export_data()
        self.assertIsNotNone(data)
        return data["clips"][0]["path"]

    def test_enabled_with_proxy_file_uses_proxy(self):
        self.proxy.write_bytes(b"proxy")
        self.window._proxy_manager.set_settings(
            {"enabled": True, "folder": "proxies"}
        )
        self.assertEqual(self._preview_clip_path(), str(self.proxy))

    def test_disabled_uses_source_even_if_proxy_exists(self):
        self.proxy.write_bytes(b"proxy")
        self.window._proxy_manager.set_settings(
            {"enabled": False, "folder": "proxies"}
        )
        self.assertEqual(self._preview_clip_path(), str(self.source))

    def test_enabled_without_proxy_file_falls_back_to_source(self):
        self.window._proxy_manager.set_settings(
            {"enabled": True, "folder": "proxies"}
        )
        self.assertEqual(self._preview_clip_path(), str(self.source))


if __name__ == "__main__":
    unittest.main()
