"""Headless unit tests for export_helpers module."""

import unittest
from pathlib import Path

from src.core.export_helpers import (
    build_srt_document,
    escape_ffmetadata,
    build_ffmetadata_chapters,
    merge_export_settings,
    sanitize_output_stem,
    sequence_render_geometry,
)
from src.core.subtitles import SubtitleCue
from src.core.markers import Marker


class TestExportHelpers(unittest.TestCase):
    def test_build_srt_document(self):
        cues = [
            SubtitleCue(start_ms=2000, end_ms=4000, text="Second line", speaker="Bob"),
            SubtitleCue(start_ms=0, end_ms=1500, text="First line"),
        ]
        srt = build_srt_document(cues)
        expected = (
            "1\n"
            "00:00:00,000 --> 00:00:01,500\n"
            "First line\n\n"
            "2\n"
            "00:00:02,000 --> 00:00:04,000\n"
            "Bob: Second line\n"
        )
        self.assertEqual(srt, expected)

    def test_build_srt_document_empty(self):
        self.assertEqual(build_srt_document([]), "")

    def test_escape_ffmetadata(self):
        self.assertEqual(escape_ffmetadata("a=b;c#d\ne\\f"), "a\\=b\\;c\\#d\\\ne\\\\f")

    def test_build_ffmetadata_chapters(self):
        markers = [
            Marker(time_ms=0, label="Intro", duration_ms=5000),
            Marker(time_ms=5000, label="Pointless", duration_ms=0),  # Should be skipped
            Marker(time_ms=5000, label="Chapter = 1", duration_ms=10000),
        ]
        metadata = build_ffmetadata_chapters(markers)
        expected = (
            ";FFMETADATA1\n"
            "[CHAPTER]\n"
            "TIMEBASE=1/1000\n"
            "START=0\n"
            "END=5000\n"
            "title=Intro\n"
            "[CHAPTER]\n"
            "TIMEBASE=1/1000\n"
            "START=5000\n"
            "END=15000\n"
            "title=Chapter \\= 1\n"
        )
        self.assertEqual(metadata, expected)

    def test_sanitize_output_stem(self):
        self.assertEqual(sanitize_output_stem(" My  Awesome Video!! "), "My_Awesome_Video")
        self.assertEqual(sanitize_output_stem("file/name:test?.mp4"), "file_name_test_.mp4")
        self.assertEqual(sanitize_output_stem("  ...  "), "export")
        self.assertEqual(sanitize_output_stem(""), "export")


class TestExportSettingsMerge(unittest.TestCase):
    def test_custom_dialog_keeps_the_panel_preset(self):
        panel = {"preset": "youtube_1080p", "resolution": "1920x1080", "fps": 30}
        dialog = {"preset": "custom", "output_path": "/tmp/out.mp4"}
        merged = merge_export_settings(panel, dialog)
        self.assertEqual(merged["preset"], "youtube_1080p")
        self.assertEqual(Path(str(merged["output_path"])), Path("/tmp/out.mp4"))
        self.assertEqual(merged["resolution"], "1920x1080")

    def test_concrete_dialog_preset_wins(self):
        panel = {"preset": "youtube_1080p", "resolution": "1920x1080", "fps": 30}
        dialog = {"preset": "shorts_9_16", "output_path": "/tmp/out.mp4"}
        merged = merge_export_settings(panel, dialog)
        self.assertEqual(merged["preset"], "shorts_9_16")
        self.assertEqual(merged["resolution"], "1080x1920")
        self.assertEqual(merged["fps"], 30)

    def test_preset_defines_the_timeline_geometry(self):
        geometry = sequence_render_geometry(
            {"preset": "shorts_9_16"}, {"resolution": "1920x1080", "fps": 30}
        )
        self.assertEqual(geometry, ("1080x1920", 30))

    def test_timeline_keeps_its_own_geometry_without_a_preset(self):
        geometry = sequence_render_geometry(
            {"preset": "custom"}, {"resolution": "2560x1440", "fps": 24}
        )
        self.assertEqual(geometry, ("2560x1440", 24))

    def test_panel_fps_wins_over_sequence_fps(self):
        # Real-test repro: panel FPS 30 with 100 fps source clips must
        # render 30 fps, not inherit the sequence's detected 100 fps.
        _, fps = sequence_render_geometry(
            {"preset": "custom", "fps": 30},
            {"resolution": "1920x1080", "fps": 100},
        )
        self.assertEqual(fps, 30)

    def test_panel_fps_wins_over_preset_fps(self):
        # Editing the panel FPS after choosing a preset is an explicit
        # user choice and must not be overridden by the preset.
        _, fps = sequence_render_geometry(
            {"preset": "shorts_9_16", "fps": 24},
            {"resolution": "1920x1080", "fps": 100},
        )
        self.assertEqual(fps, 24)

    def test_panel_fractional_fps_preserved(self):
        _, fps = sequence_render_geometry(
            {"fps": 29.97}, {"resolution": "1920x1080", "fps": 24}
        )
        self.assertAlmostEqual(fps, 29.97)


if __name__ == "__main__":
    unittest.main()
