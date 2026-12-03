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

    def test_expand_leaves_unknown_tokens_untouched(self):
        self.assertEqual(expand("var(--nope)"), "var(--nope)")

    def test_panels_do_not_apply_unexpanded_var(self):
        for rel in PANEL_FILES:
            source = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn('setStyleSheet("var(--', source, rel)
            self.assertNotIn("setStyleSheet(f\"var(--", source, rel)


if __name__ == "__main__":
    unittest.main()
