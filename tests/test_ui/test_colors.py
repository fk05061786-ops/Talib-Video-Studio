"""Tests for Qt stylesheet palette expansion.

Qt's QSS parser has no CSS custom properties, so ``var(--token)``
references must be expanded to literal colors before being applied.
"""

import unittest
from pathlib import Path

from src.ui.colors import PALETTE, expand

ROOT = Path(__file__).resolve().parents[2]

PANEL_FILES = (
    "src/ui/panels/media_bin.py",
    "src/ui/panels/monitor.py",
    "src/ui/panels/export_panel.py",
)


class TestColorExpansion(unittest.TestCase):
    def test_expand_replaces_known_tokens(self):
        text = "background-color: var(--bg-light); color: var(--text-primary);"
        result = expand(text)
        self.assertNotIn("var(--", result)
        self.assertIn(PALETTE["bg-light"], result)
        self.assertIn(PALETTE["text-primary"], result)

    def test_premiere_palette_tokens(self):
        # THEME_PLAN.md phase 1: Premiere-like dark values + new tokens.
        self.assertEqual(PALETTE["accent-blue"], "#2680eb")
        self.assertEqual(PALETTE["bg-dark"], "#1f1f1f")
        self.assertEqual(PALETTE["bg-mid"], "#232323")
        self.assertEqual(PALETTE["border-dark"], "#3a3a3a")
        self.assertEqual(PALETTE["text-primary"], "#e6e6e6")
        self.assertEqual(PALETTE["text-secondary"], "#9a9a9a")
        self.assertEqual(PALETTE["danger"], "#e05a4e")
        for name in ("track-video", "track-audio", "selected"):
            self.assertIn(name, PALETTE)

    def test_expand_leaves_unknown_tokens_untouched(self):
        self.assertEqual(expand("var(--nope)"), "var(--nope)")

    def test_theme_qss_is_token_driven(self):
        # THEME_PLAN.md phase 2: theme.qss uses palette tokens and the
        # expanded sheet (as loaded in src/main.py) has none left.
        qss = (ROOT / "src" / "ui" / "theme.qss").read_text(encoding="utf-8")
        self.assertIn("var(--accent-blue)", qss)
        self.assertNotIn("#4a90e2", qss)  # old hardcoded accent gone
        expanded = expand(qss)
        self.assertNotIn("var(--", expanded)
        self.assertIn(PALETTE["accent-blue"], expanded)
        self.assertIn(PALETTE["bg-dark"], expanded)

    def test_spin_arrow_assets_wired(self):
        # Visual review (VR): stylesheet-active spin/combo arrows have
        # no glyph without an image; qss references PNG placeholders
        # that src/main.py substitutes with bundle-absolute paths.
        qss = (ROOT / "src" / "ui" / "theme.qss").read_text(encoding="utf-8")
        self.assertIn("url(__SPIN_UP__)", qss)
        self.assertIn("url(__SPIN_DOWN__)", qss)
        self.assertIn("QSpinBox::up-arrow", qss)
        self.assertIn("QComboBox::down-arrow", qss)
        for name in ("spin_up.png", "spin_down.png"):
            asset = ROOT / "src" / "ui" / "assets" / name
            self.assertTrue(asset.is_file(), name)
            self.assertGreater(asset.stat().st_size, 0, name)
        main_src = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
        self.assertIn("spin_up.png", main_src)
        self.assertIn("__SPIN_DOWN__", main_src)

    def test_inline_hex_swept_to_palette(self):
        # THEME_PLAN.md phase 3: inline hex in panels/main window now
        # comes from PALETTE tokens. Premiere Phase 1: monitor and
        # main_window no longer carry inline stylesheets at all (QSS
        # objectNames / dynamic properties instead); timeline still
        # reads PALETTE for QGraphics painting. Premiere Phase 4:
        # workspace panels are tokenized to QSS objectNames too (no
        # PALETTE import, no inline stylesheets).
        files = (
            "src/ui/main_window.py",
            "src/ui/panels/monitor.py",
            "src/ui/panels/timeline.py",
            "src/ui/panels/workspace.py",
        )
        old_hexes = ("#4a90e2", "#e74c3c", "#909090", "#2c3e50", "#34495e")
        for rel in files:
            source = (ROOT / rel).read_text(encoding="utf-8")
            for token in old_hexes:
                self.assertNotIn(token, source, f"{rel} still has {token}")
        timeline = (ROOT / "src/ui/panels/timeline.py").read_text(encoding="utf-8")
        self.assertIn("PALETTE", timeline)
        workspace = (ROOT / "src/ui/panels/workspace.py").read_text(encoding="utf-8")
        self.assertNotIn("setStyleSheet", workspace)
        monitor = (ROOT / "src/ui/panels/monitor.py").read_text(encoding="utf-8")
        self.assertNotIn("setStyleSheet", monitor)
        main_window = (ROOT / "src/ui/main_window.py").read_text(encoding="utf-8")
        self.assertNotIn("#2ecc71", main_window)
        self.assertIn('setProperty(\n            "ffmpegState"', main_window)

    def test_panels_do_not_apply_unexpanded_var(self):
        for rel in PANEL_FILES:
            source = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn('setStyleSheet("var(--', source, rel)
            self.assertNotIn("setStyleSheet(f\"var(--", source, rel)


if __name__ == "__main__":
    unittest.main()
