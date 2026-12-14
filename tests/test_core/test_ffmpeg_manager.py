"""Tests for FFmpeg detection, verification and configuration."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

from src.utils.ffmpeg_manager import (
    FFmpegManager,
    default_config_path,
    probe_binary,
)

POSIX_ONLY = unittest.skipIf(
    os.name == "nt", "requires a POSIX /bin/sh fake executable"
)


def fake_binary(path: Path, version: str, ok: bool = True) -> Path:
    """Create a tiny executable that behaves like ``ffmpeg -version``."""
    exit_code = 0 if ok else 3
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"#!/bin/sh\necho '{version}'\nexit {exit_code}\n", encoding="utf-8"
    )
    path.chmod(0o755)
    return path


class TestProbeBinary(unittest.TestCase):
    @POSIX_ONLY
    def test_probe_success(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = fake_binary(Path(directory) / "ffmpeg", "ffmpeg version 7.2.1-test")
            result = probe_binary(binary)
            self.assertTrue(result.ok)
            self.assertEqual(result.version, "7.2.1")
            self.assertEqual(result.path, str(binary))

    def test_probe_missing(self):
        result = probe_binary("definitely_missing_ffmpeg_binary")
        self.assertFalse(result.ok)
        self.assertIn("not found", result.error)

    @POSIX_ONLY
    def test_probe_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = fake_binary(
                Path(directory) / "ffmpeg", "boom", ok=False
            )
            result = probe_binary(binary)
            self.assertFalse(result.ok)
            self.assertIn("-version failed", result.error)


class TestFFmpegManager(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config_file = self.root / "settings" / "ffmpeg.json"
        self.ffmpeg = fake_binary(
            self.root / "bin_on_path" / "ffmpeg", "ffmpeg version 6.1.1-test"
        )
        self.ffprobe = fake_binary(
            self.root / "bin_on_path" / "ffprobe", "ffprobe version 6.1.1-test"
        )
        self.path_env = str(self.ffmpeg.parent)

    def tearDown(self):
        self.temp.cleanup()

    def manager(self, **kwargs):
        return FFmpegManager(
            config_file=self.config_file,
            path_env=kwargs.pop("path_env", self.path_env),
            **kwargs,
        )

    @POSIX_ONLY
    def test_detect_from_path(self):
        status = self.manager().detect()
        self.assertTrue(status.ok, status.summary())
        self.assertEqual(status.ffmpeg.version, "6.1.1")
        self.assertEqual(status.ffprobe.version, "6.1.1")

    def test_detect_missing_reports_actionable_error(self):
        manager = FFmpegManager(config_file=self.config_file, path_env="")
        error = manager.validate()
        self.assertIsNotNone(error)
        self.assertIn("FFmpeg not found", error)
        self.assertIn("PATH", error)
        self.assertIn("configure", error.lower())

    def test_probe_candidates_does_not_mutate_config(self):
        manager = self.manager()
        before = manager.configured_paths()
        status = manager.probe_candidates(
            self.root / "missing" / "ffmpeg", self.ffprobe
        )
        self.assertFalse(status.ok)
        self.assertEqual(manager.configured_paths(), before)

    @POSIX_ONLY
    def test_configure_persists_and_reloads(self):
        manager = self.manager()
        status = manager.configure(self.ffmpeg, self.ffprobe)
        self.assertTrue(status.ok, status.summary())
        self.assertTrue(self.config_file.is_file())
        fresh = FFmpegManager(config_file=self.config_file, path_env="")
        self.assertTrue(fresh.detect().ok)
        self.assertEqual(fresh.configured_paths()[0], str(self.ffmpeg))

    def test_explicit_config_overrides_saved(self):
        saved = self.manager()
        saved.configure(self.ffmpeg, self.ffprobe)
        explicit = self.manager(
            config={"FFMPEG_PATH": str(self.ffmpeg)},
            base_dir=self.root,
        )
        self.assertEqual(explicit.resolve("ffmpeg"), str(self.ffmpeg))

    @POSIX_ONLY
    def test_bundled_binaries(self):
        bundled = self.root / "bundle" / "bin"
        bundled.mkdir(parents=True)
        fake_binary(bundled / "ffmpeg", "ffmpeg version 8.0.0-bundled")
        fake_binary(bundled / "ffprobe", "ffprobe version 8.0.0-bundled")
        manager = self.manager(path_env="", base_dir=self.root / "bundle")
        status = manager.detect()
        self.assertTrue(status.ok, status.summary())
        self.assertEqual(status.ffmpeg.version, "8.0.0")

    @POSIX_ONLY
    def test_status_text_mentions_versions(self):
        text = self.manager().status_text()
        self.assertIn("ffmpeg 6.1.1", text)
        self.assertIn("ffprobe 6.1.1", text)

    def test_default_config_path_is_user_data_based(self):
        # Must live under %LOCALAPPDATA%\TalibVideoStudio (not the install
        # dir / CWD, not the legacy ~/.talib-video-studio) so it stays
        # writable when running from C:\Program Files.
        import os

        from src.utils.packaging import user_data_dir

        path = default_config_path()
        self.assertEqual(path, user_data_dir() / "ffmpeg.json")
        self.assertEqual(path.parent.name, "TalibVideoStudio")
        self.assertEqual(path.name, "ffmpeg.json")
        local_appdata = os.environ.get("LOCALAPPDATA")
        if local_appdata:
            self.assertEqual(
                path.parent.parent, Path(local_appdata)
            )


if __name__ == "__main__":
    unittest.main()
