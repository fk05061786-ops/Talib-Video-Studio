"""Tests for the top-level crash log written by ``src.main``."""

from __future__ import annotations

import faulthandler
import os
import sys
import tempfile
import unittest
from pathlib import Path

from src import main as app_main
from src.main import (
    ERROR_LOG_NAME,
    FAULTHANDLER_LOG_NAME,
    _enable_faulthandler,
    _format_qt_message,
    _qt_message_handler,
    _write_error_log,
)


class _FakeQtContext:
    category = "test.category"
    file = "thing.cpp"
    line = 42


class TestErrorLog(unittest.TestCase):
    def test_explicit_exception_is_written(self):
        original = Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            os.chdir(directory)
            try:
                try:
                    raise ValueError("boom")
                except ValueError:
                    exc_type, exc_value, exc_tb = sys.exc_info()
                    path = _write_error_log(exc_type, exc_value, exc_tb)
                text = Path(path).read_text(encoding="utf-8")
            finally:
                os.chdir(original)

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
                faulthandler.disable()
                if app_main._FAULTHANDLER_FILE is not None:
                    app_main._FAULTHANDLER_FILE.close()
                    app_main._FAULTHANDLER_FILE = None
        self.assertEqual(Path(returned).name, FAULTHANDLER_LOG_NAME)
        self.assertIn("faulthandler enabled", text)

    def test_qt_warning_is_appended_but_debug_and_info_are_not(self):
        original = Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            os.chdir(directory)
            try:
                error_log = Path(directory) / ERROR_LOG_NAME
                _qt_message_handler(0, _FakeQtContext(), "just debug")
                _qt_message_handler(4, _FakeQtContext(), "just info")
                self.assertFalse(error_log.exists())
                # Real QtMsgType values: Warning=1 (Info=4, Fatal=3).
                _qt_message_handler(1, _FakeQtContext(), "careful now")
                text = error_log.read_text(encoding="utf-8")
            finally:
                os.chdir(original)

        self.assertIn("QtWarningMsg [test.category] thing.cpp:42: careful now", text)

    def test_qt_fatal_mode_formats_without_aborting(self):
        text = _format_qt_message(3, _FakeQtContext(), "boom")
        self.assertEqual(
            text, "QtFatalMsg [test.category] thing.cpp:42: boom"
        )


if __name__ == "__main__":
    unittest.main()
