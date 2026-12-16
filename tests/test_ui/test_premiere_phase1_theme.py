"""Premiere Pro UI Phase 1: theme tokens, QSS polish, no inline styles.

Covers PREMIERE_PRO_UI_PLAN Phase 1 (G1/G2/G10/G15, D3): light timecode
tokens, panel-tab/dock-title and tab-bar accent underline, tokenized
splitter/scrollbar/status colors, and removal of inline stylesheet
overrides on the monitor panel, timeline track headers, and the FFmpeg
status label in favour of QSS objectNames and dynamic properties.
"""

import os
import re
import unittest
from pathlib import Path

from src.ui.colors import PALETTE, expand

ROOT = Path(__file__).resolve().parents[2]
QSS_PATH = ROOT / "src" / "ui" / "theme.qss"

try:
    from PySide6.QtWidgets import QApplication

    HAS_QT = hasattr(QApplication, "exec")
except Exception:
    HAS_QT = False


def _expanded_sheet() -> str:
    """Expanded theme sheet as src/main.py applies it (spin assets wired)."""
    text = QSS_PATH.read_text(encoding="utf-8")
    for placeholder, name in (
        ("__SPIN_UP__", "spin_up.png"),
        ("__SPIN_DOWN__", "spin_down.png"),
    ):
        asset = (ROOT / "src" / "ui" / "assets" / name).as_posix()
        text = text.replace(placeholder, asset)
    return expand(text)


class TestPremierePhase1Tokens(unittest.TestCase):
    def test_new_and_updated_tokens(self):
        expected = {
            # D3/G1: light digits on near-black, green gone.
            "timecode-fg": "#e6e6e6",
            "timecode-bg": "#101010",
            # G2 panel-tab / dock title.
            "panel-tab-bg": "#232323",
            "panel-tab-active-fg": "#e6e6e6",
            "panel-header-bg": "#2a2a2a",
            # G10/G15 control states (former theme.qss literals).
            "splitter-bg": "#101010",
            "splitter-hover": "#2680eb",
            "scrollbar-thumb": "#4a4a4a",
            "disabled-fg": "#666666",
            "checked-bg": "#2f5f8f",
            "hover-bg": "#3a3a3a",
            "separator-bg": "#101010",
            # Step 1.2 status/semantic tokens (behaviour unchanged).
            "status-dirty": "#f0c674",
            "status-timeline": "#9fb3c8",
            "status-ffmpeg": "#7fa6c9",
            "status-ok": "#2ecc71",
        }
        for name, value in expected.items():
            self.assertEqual(PALETTE.get(name), value, name)
        self.assertNotEqual(PALETTE["timecode-fg"], "#5ce65c")

    def test_theme_qss_has_no_literal_hex_colors(self):
        raw = QSS_PATH.read_text(encoding="utf-8")
        without_comments = re.sub(r"/\*.*?\*/", "", raw, flags=re.S)
        literals = re.findall(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b", without_comments)
        self.assertEqual(literals, [])
        # Every Phase 1 token is actually referenced by the sheet.
        for name in (
            "panel-tab-bg",
            "panel-tab-active-fg",
            "panel-header-bg",
            "splitter-hover",
            "scrollbar-thumb",
            "disabled-fg",
            "checked-bg",
            "hover-bg",
            "separator-bg",
            "status-dirty",
            "status-timeline",
            "status-ffmpeg",
            "status-ok",
            "timecode-fg",
            "timecode-bg",
        ):
            self.assertIn(f"var(--{name})", raw, name)

    def test_expanded_sheet_fully_token_driven(self):
        expanded = _expanded_sheet()
        self.assertNotIn("var(--", expanded)
        self.assertIn(PALETTE["timecode-fg"], expanded)
        self.assertNotIn("#5ce65c", expanded)

    def test_premiere_panel_tab_rules_present(self):
        raw = QSS_PATH.read_text(encoding="utf-8")
        self.assertIn("QDockWidget::title", raw)
        self.assertIn(
            "border-bottom: 2px solid var(--accent-blue)", raw
        )  # dock title + selected tab accent underline
        self.assertIn("QTabBar::tab:selected", raw)
        self.assertIn("QTabBar::tab:hover", raw)
        self.assertIn("QSplitter::handle:hover", raw)
        self.assertIn("var(--splitter-hover)", raw)
        self.assertIn('QLabel#ffmpeg-status[ffmpegState="ok"]', raw)
        self.assertIn('QLabel#ffmpeg-status[ffmpegState="missing"]', raw)
        self.assertIn('"Consolas"', raw)  # timecode fallback (D3)

    def test_no_inline_stylesheets_on_monitors_or_track_headers(self):
        monitor = (ROOT / "src/ui/panels/monitor.py").read_text(encoding="utf-8")
        player = (ROOT / "src/ui/player.py").read_text(encoding="utf-8")
        timeline = (ROOT / "src/ui/panels/timeline.py").read_text(encoding="utf-8")
        self.assertNotIn("setStyleSheet", monitor)
        self.assertNotIn("setStyleSheet", player)
        self.assertNotIn("setStyleSheet", timeline)
        for marker in (
            '"monitor-display-frame"',
            '"monitor-label"',
            '"monitor-overlay"',
            '"monitor-scrubber"',
            '"track-header-name"',
            '"track-header-video"',
            '"track-header-audio"',
        ):
            self.assertTrue(marker in monitor or marker in timeline, marker)
        # FFmpeg status is a dynamic property, not an inline color literal.
        main_window = (ROOT / "src/ui/main_window.py").read_text(encoding="utf-8")
        self.assertNotIn("#2ecc71", main_window)
        self.assertNotIn("setStyleSheet", main_window.split("def _refresh_ffmpeg_status")[1].split("def ")[0])


@unittest.skipUnless(HAS_QT, "PySide6 is not installed in this environment")
class TestPremierePhase1Widgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_monitor_and_trackheader_qss_driven_no_parse_warnings(self):
        from PySide6.QtCore import qInstallMessageHandler
        from PySide6.QtWidgets import QDockWidget, QLabel, QSplitter, QTabBar

        from src.ui.panels.monitor import MonitorPanel
        from src.ui.panels.timeline import TrackHeader

        messages = []

        def handler(mode, context, message):
            messages.append(message)

        widgets = []
        previous = qInstallMessageHandler(handler)
        try:
            self.app.setStyleSheet(_expanded_sheet())

            panel = MonitorPanel()
            widgets.append(panel)
            panel.show()

            # Timecode label is governed by the QSS timecode-display rule.
            self.assertEqual(panel._timecode_label.objectName(), "timecode-display")
            self.assertEqual(panel._timecode_label.styleSheet(), "")
            self.assertEqual(panel._source_frame.objectName(), "monitor-display-frame")
            self.assertEqual(panel._program_frame.objectName(), "monitor-display-frame")
            self.assertEqual(panel._scrubber.objectName(), "monitor-scrubber")
            self.assertEqual(panel._scrubber.styleSheet(), "")
            self.assertEqual(panel._source_overlay.objectName(), "monitor-overlay")
            self.assertEqual(panel._source_overlay.styleSheet(), "")
            self.assertTrue(panel._source_frame.property("monitorActive"))
            self.assertFalse(panel._program_frame.property("monitorActive"))

            # Switching monitors flips the QSS dynamic property only.
            panel.set_active_monitor("program")
            self.assertFalse(panel._source_frame.property("monitorActive"))
            self.assertTrue(panel._program_frame.property("monitorActive"))
            self.assertEqual(panel._source_frame.styleSheet(), "")
            self.assertEqual(panel._program_frame.styleSheet(), "")
            panel.set_active_monitor("source")
            self.assertTrue(panel._source_frame.property("monitorActive"))

            video_header = TrackHeader("V1", "video")
            audio_header = TrackHeader("A1", "audio")
            widgets.extend([video_header, audio_header])
            self.assertEqual(video_header.objectName(), "track-header-video")
            self.assertEqual(audio_header.objectName(), "track-header-audio")
            self.assertEqual(video_header.styleSheet(), "")
            self.assertEqual(video_header.name_label.objectName(), "track-header-name")
            self.assertEqual(video_header.name_label.styleSheet(), "")

            dock = QDockWidget("Effects")
            dock.setWidget(QLabel("placeholder"))
            tabs = QTabBar()
            tabs.addTab("Project")
            tabs.addTab("Effects")
            splitter = QSplitter()
            splitter.addWidget(QLabel("left"))
            splitter.addWidget(QLabel("right"))
            status = QLabel("FFmpeg: missing")
            status.setObjectName("ffmpeg-status")
            status.setProperty("ffmpegState", "missing")
            widgets.extend([dock, tabs, splitter, status])
            for widget in widgets:
                widget.show()
            self.app.processEvents()
        finally:
            qInstallMessageHandler(previous)
            self.app.setStyleSheet("")
            for widget in widgets:
                widget.close()
                widget.deleteLater()
            self.app.processEvents()

        parse_warnings = [
            m for m in messages if "Could not parse stylesheet" in m
        ]
        self.assertEqual(parse_warnings, [])


if __name__ == "__main__":
    unittest.main()
