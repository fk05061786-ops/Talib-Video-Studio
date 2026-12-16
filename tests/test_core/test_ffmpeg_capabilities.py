"""Tests for FFmpeg encoder detection and verified hardware fallback."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.core.ffmpeg_capabilities import (
    CRF_CODECS,
    encoder_works,
    is_hardware_encoder,
    list_video_encoders,
    resolve_encoder,
    usable_hardware_encoders,
    verified_hardware_encoder,
)


POSIX_ONLY = unittest.skipIf(
    os.name == "nt", "requires a POSIX /bin/sh fake executable"
)


def scripted_binary(path: Path, body: str) -> Path:
    path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    path.chmod(0o755)
    return path


class TestEncoderDetection(unittest.TestCase):
    def test_hardware_markers(self):
        self.assertTrue(is_hardware_encoder("h264_nvenc"))
        self.assertTrue(is_hardware_encoder("hevc_vaapi"))
        self.assertTrue(is_hardware_encoder("h264_qsv"))
        self.assertFalse(is_hardware_encoder("libx264"))
        self.assertFalse(is_hardware_encoder("libx265"))

    def test_crf_codec_list(self):
        self.assertIn("libx264", CRF_CODECS)
        self.assertIn("libx265", CRF_CODECS)
        self.assertNotIn("mpeg4", CRF_CODECS)

    @POSIX_ONLY
    def test_list_video_encoders_parses_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = scripted_binary(
                Path(tmp) / "ffmpeg",
                "echo ' V....D libx264    libx264 H.264 encoder' 1>&2\n"
                "echo ' V....D h264_nvenc NVIDIA NVENC H.264 encoder' 1>&2\n"
                "echo ' A....D aac        AAC encoder' 1>&2\n",
            )
            names = list_video_encoders(str(binary))
            self.assertIn("libx264", names)
            self.assertIn("h264_nvenc", names)
            self.assertNotIn("aac", names)

    @POSIX_ONLY
    def test_encoder_works_uses_real_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = scripted_binary(
                Path(tmp) / "ffmpeg",
                "for arg in \"$@\"; do\n"
                "  if [ \"$arg\" = \"h264_nvenc\" ]; then echo fail 1>&2; exit 1; fi\n"
                "done\nexit 0\n",
            )
            self.assertTrue(encoder_works(str(binary), "libx264"))
            self.assertFalse(encoder_works(str(binary), "h264_nvenc"))

    @POSIX_ONLY
    def test_usable_hardware_encoders_only_claims_working_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = scripted_binary(
                Path(tmp) / "ffmpeg",
                "if [ \"$2\" = \"-encoders\" ]; then\n"
                "  echo ' V....D h264_nvenc NVIDIA NVENC H.264 encoder' 1>&2\n"
                "  exit 0\n"
                "fi\n"
                "for arg in \"$@\"; do\n"
                "  if [ \"$arg\" = \"h264_nvenc\" ]; then echo fail 1>&2; exit 1; fi\n"
                "done\nexit 0\n",
            )
            usable = usable_hardware_encoders(str(binary))
            self.assertIn("h264_nvenc", usable)
            self.assertFalse(usable["h264_nvenc"])
            self.assertIsNone(verified_hardware_encoder(str(binary)))

    def test_encoder_probe_uses_realistic_frame_size(self):
        """AMF rejects 64x64 probes; the probe must use a real size."""
        encoder_works.cache_clear()
        with mock.patch(
            "src.core.ffmpeg_capabilities.subprocess.run",
            return_value=mock.Mock(returncode=0),
        ) as run:
            self.assertTrue(encoder_works("ffmpeg", "h264_amf"))
        cmd = run.call_args[0][0]
        self.assertTrue(
            any("s=256x256" in str(part) for part in cmd), cmd
        )
        self.assertFalse(any("64x64" in str(part) for part in cmd), cmd)


class TestResolveEncoder(unittest.TestCase):
    @POSIX_ONLY
    def test_cpu_encoder_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = scripted_binary(
                Path(tmp) / "ffmpeg",
                "echo ' V....D libx264 libx264 H.264 encoder' 1>&2\nexit 0\n",
            )
            encoder, note = resolve_encoder(str(binary), "libx264")
            self.assertEqual(encoder, "libx264")
            self.assertEqual(note, "")

    def test_failing_hardware_encoder_falls_back_with_a_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = scripted_binary(
                Path(tmp) / "ffmpeg",
                "if [ \"$2\" = \"-encoders\" ]; then\n"
                "  echo ' V....D h264_nvenc NVIDIA NVENC H.264 encoder' 1>&2\n"
                "  exit 0\n"
                "fi\n"
                "for arg in \"$@\"; do\n"
                "  if [ \"$arg\" = \"h264_nvenc\" ]; then echo fail 1>&2; exit 1; fi\n"
                "done\nexit 0\n",
            )
            encoder, note = resolve_encoder(str(binary), "h264_nvenc")
            self.assertEqual(encoder, "libx264")
            self.assertIn("not usable", note)

    @POSIX_ONLY
    def test_unknown_encoder_falls_back_with_a_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = scripted_binary(
                Path(tmp) / "ffmpeg",
                "echo ' V....D libx264 libx264 H.264 encoder' 1>&2\nexit 0\n",
            )
            encoder, note = resolve_encoder(str(binary), "libsvtav1")
            self.assertEqual(encoder, "libx264")
            self.assertIn("not available", note)

    @POSIX_ONLY
    def test_encoder_parser_skips_the_header_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = scripted_binary(
                Path(tmp) / "ffmpeg",
                "echo 'Encoders:' 1>&2\n"
                "echo ' V..... = Video' 1>&2\n"
                "echo ' V....D libx264 libx264 H.264 encoder' 1>&2\n"
                "exit 0\n",
            )
            self.assertEqual(
                list_video_encoders(str(binary)), {"libx264"}
            )


if __name__ == "__main__":
    unittest.main()
