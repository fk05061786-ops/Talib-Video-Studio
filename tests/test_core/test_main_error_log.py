"""Tests for the top-level crash log written by ``src.main``."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

from src.main import ERROR_LOG_NAME, _write_error_log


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


if __name__ == "__main__":
    unittest.main()
