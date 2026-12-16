"""Tests for the top-level crash log written by ``src.main``."""

from __future__ import annotations

import faulthandler
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import main as app_main
from src.main import (
    ERROR_LOG_NAME,
    FAULTHANDLER_LOG_NAME,
    _enable_faulthandler,
    _error_log_path,
    _format_qt_message,
    _qt_message_handler,
    _user_log_dir,
    _write_error_log,
)


class _FakeQtContext:
    category = "test.category"
    file = "thing.cpp"
    line = 42


def _reset_faulthandler() -> None:
    """Disable faulthandler and release the module-level log handle."""
    try:
        faulthandler.disable()
    except Exception:
        pass
    if app_main._FAULTHANDLER_FILE is not None:
        try:
            app_main._FAULTHANDLER_FILE.close()
        except Exception:
            pass
        app_main._FAULTHANDLER_FILE = None


class TestErrorLog(unittest.TestCase):
    def test_explicit_exception_is_written(self):
        # Logs go to %LOCALAPPDATA%\TalibVideoStudio\logs, never the CWD
        # (the CWD / install dir is read-only under C:\Program Files).
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": directory}):
                try:
                    raise ValueError("boom")
                except ValueError:
                    exc_type, exc_value, exc_tb = sys.exc_info()
                    path = _write_error_log(exc_type, exc_value, exc_tb)
                text = Path(path).read_text(encoding="utf-8")
                expected = (
                    Path(directory) / "TalibVideoStudio" / "logs" / ERROR_LOG_NAME
                )
                self.assertEqual(Path(path), expected)
                self.assertTrue(expected.is_file())

        self.assertEqual(Path(path).name, ERROR_LOG_NAME)
        self.assertIn("Traceback (most recent call last)", text)
        self.assertIn("ValueError: boom", text)

    def test_faulthandler_writes_enable_header(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / FAULTHANDLER_LOG_NAME
            try:
                returned = _enable_faulthandler(path)
                text = Path(returned).read_text(encoding="utf-8")
            finally:
                _reset_faulthandler()
        self.assertEqual(Path(returned).name, FAULTHANDLER_LOG_NAME)
        self.assertIn("faulthandler enabled", text)

    def test_qt_warning_is_appended_but_debug_and_info_are_not(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": directory}):
                error_log = (
                    Path(directory) / "TalibVideoStudio" / "logs" / ERROR_LOG_NAME
                )
                _qt_message_handler(0, _FakeQtContext(), "just debug")
                _qt_message_handler(4, _FakeQtContext(), "just info")
                self.assertFalse(error_log.exists())
                # Real QtMsgType values: Warning=1 (Info=4, Fatal=3).
                _qt_message_handler(1, _FakeQtContext(), "careful now")
                text = error_log.read_text(encoding="utf-8")

        self.assertIn("QtWarningMsg [test.category] thing.cpp:42: careful now", text)

    def test_qt_fatal_mode_formats_without_aborting(self):
        text = _format_qt_message(3, _FakeQtContext(), "boom")
        self.assertEqual(
            text, "QtFatalMsg [test.category] thing.cpp:42: boom"
        )


class TestFaulthandlerProgramFilesSafety(unittest.TestCase):
    """_enable_faulthandler must never crash startup (Program Files / EXE).

    Regression tests for the frozen-EXE crash: ``PermissionError`` opening
    the log in the read-only install/CWD dir, then ``faulthandler.enable()``
    raising ``RuntimeError: sys.stderr is None`` in the fallback because a
    windowed PyInstaller EXE has no stderr.
    """

    def tearDown(self):
        _reset_faulthandler()

    def test_default_path_is_localappdata_logs_not_cwd(self):
        with tempfile.TemporaryDirectory() as directory:
            cwd_before = Path.cwd()
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": directory}):
                self.assertEqual(
                    _user_log_dir(),
                    Path(directory) / "TalibVideoStudio" / "logs",
                )
                self.assertEqual(
                    _error_log_path(),
                    Path(directory) / "TalibVideoStudio" / "logs" / ERROR_LOG_NAME,
                )
                returned = _enable_faulthandler()
                self.assertEqual(
                    Path(returned),
                    Path(directory)
                    / "TalibVideoStudio"
                    / "logs"
                    / FAULTHANDLER_LOG_NAME,
                )
                self.assertTrue(Path(returned).is_file())
                # Nothing was written into the current working directory.
                self.assertEqual(Path.cwd(), cwd_before)
                self.assertNotEqual(Path(returned).parent, cwd_before)
                _reset_faulthandler()

    def test_no_raise_when_stderr_is_none_and_primary_raises_permission_error(self):
        with tempfile.TemporaryDirectory() as directory:
            # Primary parent is a regular file: mkdir/open under it raises
            # OSError (PermissionError/NotADirectoryError on Windows).
            blocker = Path(directory) / "blocker"
            blocker.write_text("not a dir", encoding="utf-8")
            primary = blocker / "logs" / FAULTHANDLER_LOG_NAME
            temp_root = Path(directory) / "temp"
            temp_root.mkdir()
            with mock.patch.object(sys, "stderr", None), mock.patch.object(
                app_main.tempfile, "gettempdir", return_value=str(temp_root)
            ):
                returned = _enable_faulthandler(primary)  # must not raise
            self.assertEqual(Path(returned).name, FAULTHANDLER_LOG_NAME)
            self.assertTrue(
                str(Path(returned)).startswith(str(temp_root)),
                f"expected temp fallback under {temp_root}, got {returned}",
            )
            self.assertIn("faulthandler enabled", Path(returned).read_text(encoding="utf-8"))
            _reset_faulthandler()

    def test_no_raise_when_stderr_is_none(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / FAULTHANDLER_LOG_NAME
            with mock.patch.object(sys, "stderr", None):
                returned = _enable_faulthandler(path)  # must not raise
            self.assertEqual(Path(returned), path)
            self.assertIn("faulthandler enabled", path.read_text(encoding="utf-8"))
            _reset_faulthandler()

    def test_no_raise_and_never_enables_stderr_when_all_paths_permission_error(self):
        with tempfile.TemporaryDirectory() as directory:
            primary = Path(directory) / "logs" / FAULTHANDLER_LOG_NAME
            with mock.patch.object(sys, "stderr", None), mock.patch.object(
                app_main.faulthandler, "enable"
            ) as enable_mock, mock.patch(
                "builtins.open", side_effect=PermissionError(13, "Permission denied")
            ):
                returned = _enable_faulthandler(primary)  # must not raise
            # faulthandler.enable() with no file would raise RuntimeError
            # when sys.stderr is None; it must never be called here.
            enable_mock.assert_not_called()
            self.assertEqual(Path(returned), primary)
            self.assertIsNone(app_main._FAULTHANDLER_FILE)

    def test_default_permission_error_falls_back_to_tempdir(self):
        with tempfile.TemporaryDirectory() as directory:
            blocker = Path(directory) / "blocker"
            blocker.write_text("not a dir", encoding="utf-8")
            bad_local_appdata = blocker / "LocalAppData"
            temp_root = Path(directory) / "temp"
            temp_root.mkdir()
            with mock.patch.dict(
                os.environ, {"LOCALAPPDATA": str(bad_local_appdata)}
            ), mock.patch.object(sys, "stderr", None), mock.patch.object(
                app_main.tempfile, "gettempdir", return_value=str(temp_root)
            ):
                returned = _enable_faulthandler()  # must not raise
            self.assertEqual(
                Path(returned),
                temp_root / "TalibVideoStudio" / "logs" / FAULTHANDLER_LOG_NAME,
            )
            self.assertTrue(Path(returned).is_file())
            _reset_faulthandler()


if __name__ == "__main__":
    unittest.main()
