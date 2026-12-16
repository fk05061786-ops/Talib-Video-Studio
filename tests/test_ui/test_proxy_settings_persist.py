"""A2 regression tests: proxy settings must persist across project
save/reopen, and partial settings dicts (the media-import path applies
only input_path/resolution/fps) must not reset proxy/grade/chroma
widgets to defaults.
"""

import os
import tempfile
import unittest
from pathlib import Path

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


def _set_nondefault_proxy(panel):
    panel._proxy_enabled.setChecked(True)
    panel._proxy_scale_slider.setValue(29)
    panel._proxy_resolution_combo.setCurrentText("640x360")


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestPartialSettingsKeepProxy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from src.ui.panels.export_panel import ExportPanel

        self.panel = ExportPanel()
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def test_import_partial_dict_does_not_reset_proxy(self):
        _set_nondefault_proxy(self.panel)
        self.assertEqual(self.panel.proxy_settings()["resolution"], "640x360")
        # Exact partial dict MainWindow.handle_import applies after import.
        self.panel.set_export_settings(
            {"input_path": Path("in.mp4"), "resolution": "1920x1080", "fps": 30}
        )
        self.assertEqual(
            self.panel.proxy_settings(),
            {
                "enabled": True,
                "scale": 0.29,
                "resolution": "640x360",
                "folder": "proxies",
            },
        )

    def test_import_partial_dict_does_not_reset_grade_or_chroma(self):
        self.panel._brightness_slider.setValue(57)
        self.panel._chroma_enabled.setChecked(True)
        self.panel.set_export_settings(
            {"input_path": Path("in.mp4"), "resolution": "1920x1080", "fps": 30}
        )
        self.assertEqual(self.panel.grade_settings()["brightness"], 0.57)
        self.assertTrue(self.panel.chroma_settings()["enabled"])

    def test_full_settings_dict_still_applies_proxy(self):
        self.panel.set_export_settings(
            {
                "proxy": {
                    "enabled": True,
                    "scale": 0.29,
                    "resolution": "640x360",
                    "folder": "proxies",
                }
            }
        )
        self.assertEqual(
            self.panel.proxy_settings(),
            {
                "enabled": True,
                "scale": 0.29,
                "resolution": "640x360",
                "folder": "proxies",
            },
        )


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestProxyPersistSaveReopen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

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

    def test_proxy_survives_save_reopen_and_import(self):
        from src.core.project_file import load_project, save_project

        expected = {
            "enabled": True,
            "scale": 0.29,
            "resolution": "640x360",
            "folder": "proxies",
        }
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "proj.tvs"
            first = self._window()
            _set_nondefault_proxy(first._export_panel)
            ok, _msg = save_project(target, first._build_document())
            self.assertTrue(ok)
            self._close(first)

            second = self._window()
            document, _msg = load_project(target)
            self.assertIsNotNone(document)
            second._restore_document(document, target)
            self.app.processEvents()
            self.assertEqual(second._export_panel.proxy_settings(), expected)
            self.assertEqual(
                second._proxy_manager.settings.to_dict(), expected
            )
            self.assertTrue(second._use_proxies_action.isChecked())
            # Importing more media after reopen must not wipe it either.
            second._export_panel.set_export_settings(
                {
                    "input_path": Path("in.mp4"),
                    "resolution": "1920x1080",
                    "fps": 30,
                }
            )
            self.assertEqual(second._export_panel.proxy_settings(), expected)
            self._close(second)

    def test_proxy_widget_changes_emit_settings_changed(self):
        window = self._window()
        received = []
        window._export_panel.export_settings_changed.connect(received.append)
        _set_nondefault_proxy(window._export_panel)
        self.app.processEvents()
        self.assertTrue(received, "proxy edits must emit export_settings_changed")
        self.assertEqual(received[-1]["proxy"]["resolution"], "640x360")
        self.assertTrue(received[-1]["proxy"]["enabled"])
        self._close(window)

    def test_old_project_without_proxy_key_gets_defaults_everywhere(self):
        from src.core.project_file import (
            ProjectDocument,
            load_project,
            save_project,
        )

        defaults = {
            "enabled": False,
            "scale": 0.5,
            "resolution": "960x540",
            "folder": "proxies",
        }
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "old.tvs"
            ok, _msg = save_project(
                target,
                ProjectDocument(name="Old", export_settings={"fps": 30}),
            )
            self.assertTrue(ok)

            window = self._window()
            _set_nondefault_proxy(window._export_panel)
            window._proxy_manager.set_settings(
                window._export_panel.proxy_settings()
            )
            window._use_proxies_action.setChecked(True)
            document, _msg = load_project(target)
            self.assertIsNotNone(document)
            self.assertNotIn("proxy", document.export_settings)
            window._restore_document(document, target)
            self.app.processEvents()
            self.assertEqual(window._export_panel.proxy_settings(), defaults)
            self.assertEqual(
                window._proxy_manager.settings.to_dict(), defaults
            )
            self.assertFalse(window._use_proxies_action.isChecked())
            self._close(window)

    def test_partial_proxy_subkeys_fall_back_to_defaults(self):
        from src.core.project_file import (
            ProjectDocument,
            load_project,
            save_project,
        )

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "partial.tvs"
            ok, _msg = save_project(
                target,
                ProjectDocument(
                    name="Partial", export_settings={"proxy": {"scale": 0.29}}
                ),
            )
            self.assertTrue(ok)
            window = self._window()
            document, _msg = load_project(target)
            self.assertIsNotNone(document)
            window._restore_document(document, target)
            self.app.processEvents()
            expected = {
                "enabled": False,
                "scale": 0.29,
                "resolution": "960x540",
                "folder": "proxies",
            }
            self.assertEqual(window._export_panel.proxy_settings(), expected)
            self.assertEqual(
                window._proxy_manager.settings.to_dict(), expected
            )
            self._close(window)


if __name__ == "__main__":
    unittest.main()
