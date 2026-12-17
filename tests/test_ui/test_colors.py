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
        # Phase 4 moved QSS loading/expansion into src/ui/theme.py.
        main_src = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
        self.assertIn("apply_theme(app, load_theme())", main_src)
        theme_src = (ROOT / "src" / "ui" / "theme.py").read_text(encoding="utf-8")
        self.assertIn("spin_up.png", theme_src)
        self.assertIn("__SPIN_DOWN__", theme_src)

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
        # Phase 4: paint reads resolve the active palette at paint time.
        self.assertIn("active_palette", timeline)
        workspace = (ROOT / "src/ui/panels/workspace.py").read_text(encoding="utf-8")
        self.assertNotIn("setStyleSheet", workspace)
        monitor = (ROOT / "src/ui/panels/monitor.py").read_text(encoding="utf-8")
        self.assertNotIn("setStyleSheet", monitor)
        main_window = (ROOT / "src/ui/main_window.py").read_text(encoding="utf-8")
        self.assertNotIn("#2ecc71", main_window)
        self.assertIn('setProperty(\n            "ffmpegState"', main_window)

    def test_premium_phase1_semantic_tokens(self):
        # Premium Phase 1: additive semantic layer; legacy pinned values
        # above must not move (saved themes/workspaces rely on them).
        expected_aliases = {
            "surface-1": PALETTE["bg-dark"],
            "surface-2": PALETTE["bg-mid"],
            "surface-3": PALETTE["bg-light"],
            "border-strong": PALETTE["scrollbar-thumb"],
            "border-focus": PALETTE["accent-blue"],
            "toolbar-bg": PALETTE["bg-mid"],
            "dock-title-bg": PALETTE["panel-tab-bg"],
            "selected-soft": PALETTE["checked-bg"],
            "input-bg": PALETTE["bg-light"],
            "input-bg-focus": PALETTE["bg-mid"],
            "success": PALETTE["status-ok"],
            "warning": PALETTE["status-dirty"],
        }
        for name, value in expected_aliases.items():
            self.assertEqual(PALETTE[name], value, name)
        for name in (
            "surface-0", "surface-4", "border-subtle", "text-tertiary",
            "accent-hover", "accent-pressed", "track-video-selected",
            "track-audio-selected", "clip-hidden-overlay",
            "transition-wash", "preview-black",
        ):
            self.assertIn(name, PALETTE, name)
        # Every semantic token expands like the legacy ones.
        expanded = expand("color: var(--surface-3);")
        self.assertIn(PALETTE["surface-3"], expanded)
        self.assertNotIn("var(--", expanded)
        # Paint-only 8-digit tokens are Qt #AARRGGBB strings and must
        # decode to the exact former QColor(r, g, b, a) literals.
        from PySide6.QtGui import QColor

        hidden = QColor(PALETTE["clip-hidden-overlay"])
        self.assertTrue(hidden.isValid())
        self.assertEqual(
            (hidden.red(), hidden.green(), hidden.blue(), hidden.alpha()),
            (20, 20, 20, 170),
        )
        wash = QColor(PALETTE["transition-wash"])
        self.assertTrue(wash.isValid())
        self.assertEqual(
            (wash.red(), wash.green(), wash.blue(), wash.alpha()),
            (255, 255, 255, 45),
        )

    def test_premium_theme_uses_semantic_tokens_and_migrated_panels(self):
        qss = (ROOT / "src" / "ui" / "theme.qss").read_text(encoding="utf-8")
        for token in ("surface-2", "surface-3", "border-subtle",
                      "accent-hover", "input-bg", "text-tertiary"):
            self.assertIn(f"var(--{token})", qss, token)
        self.assertNotIn("var(--", expand(qss))
        # Premium Phase 1 migration: these panels carry no inline sheets
        # (checked toggles, drop-hover, raised frames live in theme.qss).
        for rel in ("src/ui/panels/media_bin.py", "src/ui/panels/export_panel.py"):
            source = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("setStyleSheet", source, rel)

    def test_premium_phase2_icons_and_dialog_migration(self):
        # Premium Phase 2: code-drawn icons (no binary assets), toolbar
        # icon+text chrome, transport icons, dialogs danger-text in QSS.
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])  # noqa: F841
        from src.ui import icons

        for name in icons._DRAW:
            icon = icons.app_icon(name)
            self.assertFalse(icon.isNull(), name)
            pixmap = icon.pixmap(18, 18)
            image = pixmap.toImage()
            painted = sum(
                1
                for x in range(image.width())
                for y in range(image.height())
                if image.pixelColor(x, y).alpha() > 10
            )
            self.assertGreater(painted, 20, name)
        self.assertIs(icons.app_icon("play"), icons.app_icon("play"))  # cached

        main_window = (ROOT / "src" / "ui" / "main_window.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("ToolButtonTextBesideIcon", main_window)
        self.assertIn('icon_name="import"', main_window)
        self.assertIn('icon_name="export"', main_window)
        self.assertIn('set_theme_icon(self._open_action, "open")', main_window)
        self.assertIn('set_theme_icon(self._save_action, "save")', main_window)
        for rel in ("src/ui/player.py", "src/ui/panels/monitor.py"):
            source = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn('set_theme_icon(', source, rel)
            self.assertIn('"play"', source, rel)
            self.assertIn('"pause"', source, rel)

        qss = (ROOT / "src" / "ui" / "theme.qss").read_text(encoding="utf-8")
        self.assertIn('QLabel[dangerText="true"]', qss)
        self.assertIn("QWidget#preview_frame", qss)
        dialogs = (ROOT / "src" / "ui" / "dialogs.py").read_text(encoding="utf-8")
        self.assertNotIn("setStyleSheet", dialogs)

        from src.ui.dialogs import ClipPropertiesDialog

        dialog = ClipPropertiesDialog({"name": "x.mp4", "path": "Z:/nope/x.mp4"})
        self.assertTrue(dialog.path_label.property("dangerText"))
        self.assertTrue(dialog.status_label.property("dangerText"))
        self.assertEqual(dialog.path_label.styleSheet(), "")

    def test_premium_phase3_monitor_unification(self):
        # Premium Phase 3: chrome-only monitor unification — additive
        # transport-bar containers in both monitors, shared scrubber
        # states, timeline control-bar/tool-palette states in QSS.
        # No existing objectName is renamed/removed (saved workspaces
        # rely on them); no class/signal merge.
        player = (ROOT / "src/ui/player.py").read_text(encoding="utf-8")
        self.assertIn('setObjectName("monitor-transport-bar")', player)
        self.assertIn("top_bar.setLayout(top_controls)", player)
        self.assertIn("main_layout.addWidget(top_bar)", player)
        # Existing Program Monitor names/texts untouched.
        for name in ("play_btn", "pause_btn", "video_widget",
                     "timeline_slider", "preview_mode"):
            self.assertIn(f'setObjectName("{name}")', player, name)

        monitor = (ROOT / "src/ui/panels/monitor.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('setProperty("transportBar", True)', monitor)
        # Controls frame keeps its panel-container identity.
        self.assertIn('controls_frame.setObjectName("panel-container")',
                      monitor)
        for name in ("monitor-display-frame", "monitor-scrubber",
                     "goto_start_btn", "goto_end_btn"):
            self.assertIn(f'setObjectName("{name}")', monitor, name)

        qss = (ROOT / "src" / "ui" / "theme.qss").read_text(encoding="utf-8")
        self.assertIn("QFrame#monitor-transport-bar", qss)
        self.assertIn('QFrame[transportBar="true"]', qss)
        self.assertIn(
            "QSlider#monitor-scrubber::handle:hover, "
            "QSlider#timeline_slider::handle:hover", qss)
        self.assertIn(
            "QSlider#monitor-scrubber::handle:pressed, "
            "QSlider#timeline_slider::handle:pressed", qss)
        self.assertIn(
            "QFrame#timeline-control-bar { "
            "border-bottom: 1px solid var(--border-mid); }", qss)
        self.assertIn("QPushButton#tool-select:pressed", qss)
        self.assertIn("QPushButton#tool-select:focus", qss)
        self.assertNotIn("var(--", expand(qss))

    def test_phase4_light_palette_complete(self):
        # Phase 4: the light theme is a full alternative palette, so the
        # same theme.qss expands completely against either theme.
        from src.ui.colors import LIGHT_PALETTE, THEMES

        self.assertEqual(set(LIGHT_PALETTE), set(PALETTE))
        self.assertEqual(THEMES, {"dark": PALETTE, "light": LIGHT_PALETTE})
        for name, value in LIGHT_PALETTE.items():
            self.assertIsInstance(value, str, name)
            self.assertTrue(value, name)
        self.assertNotEqual(LIGHT_PALETTE["surface-1"], PALETTE["surface-1"])
        # Dark stays the default and its values are untouched.
        self.assertEqual(PALETTE["surface-1"], "#1f1f1f")

    def test_phase4_expand_accepts_explicit_palette(self):
        from src.ui.colors import LIGHT_PALETTE

        self.assertEqual(
            expand("color: var(--surface-1);", LIGHT_PALETTE),
            f"color: {LIGHT_PALETTE['surface-1']};",
        )
        # Default expansion remains the dark palette regardless of the
        # active theme so existing callers keep their output.
        self.assertEqual(
            expand("color: var(--surface-1);"),
            f"color: {PALETTE['surface-1']};",
        )

    def test_phase4_active_theme_switch_and_restore(self):
        from src.ui.colors import (
            LIGHT_PALETTE,
            active_palette,
            active_theme,
            set_active_theme,
        )

        self.assertEqual(active_theme(), "dark")
        set_active_theme("light")
        self.addCleanup(set_active_theme, "dark")
        self.assertEqual(active_theme(), "light")
        self.assertIs(active_palette(), LIGHT_PALETTE)
        qss = (ROOT / "src" / "ui" / "theme.qss").read_text(encoding="utf-8")
        expanded = expand(qss, active_palette())
        self.assertNotIn("var(--", expanded)
        self.assertIn(LIGHT_PALETTE["surface-1"], expanded)
        with self.assertRaises(ValueError):
            set_active_theme("nope")

    def test_phase4_theme_preference_roundtrip(self):
        import tempfile
        from unittest import mock

        from src.app import preferences

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ui_preferences.json"
            self.assertEqual(preferences.load_preferences(path), {})
            self.assertTrue(
                preferences.save_preferences({"theme": "light"}, path)
            )
            self.assertEqual(
                preferences.load_preferences(path)["theme"], "light"
            )
            with mock.patch.object(
                preferences, "preferences_path", return_value=path
            ):
                self.assertEqual(preferences.load_theme(), "light")
                self.assertTrue(preferences.save_theme("dark"))
                self.assertEqual(preferences.load_theme(), "dark")
            # Unknown persisted values and corrupt files fall back safely.
            preferences.save_preferences({"theme": "bogus"}, path)
            with mock.patch.object(
                preferences, "preferences_path", return_value=path
            ):
                self.assertEqual(preferences.load_theme(), "dark")
            path.write_text("not json", encoding="utf-8")
            self.assertEqual(preferences.load_preferences(path), {})

    def test_phase4_theme_switcher_wiring(self):
        theme_src = (ROOT / "src" / "ui" / "theme.py").read_text(
            encoding="utf-8"
        )
        main_src = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
        mw = (ROOT / "src" / "ui" / "main_window.py").read_text(
            encoding="utf-8"
        )
        prefs = (ROOT / "src" / "app" / "preferences.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("def load_theme_sheet(", theme_src)
        self.assertIn("def apply_theme(", theme_src)
        self.assertIn("apply_theme(app, load_theme())", main_src)
        self.assertIn("def load_theme(", prefs)
        self.assertIn("def save_theme(", prefs)
        self.assertIn("def set_theme(self, name: str)", mw)
        self.assertIn('setObjectName(f"theme-{theme_name}")', mw)
        self.assertIn("_theme_group.setExclusive(True)", mw)
        # Every paint path resolves colors per paint (theme-aware).
        for rel in (
            "src/ui/panels/timeline.py",
            "src/ui/preview_engine.py",
            "src/ui/icons.py",
            "src/ui/widgets/audio_meter.py",
            "src/ui/panels/media_bin.py",
        ):
            self.assertIn(
                "active_palette",
                (ROOT / rel).read_text(encoding="utf-8"),
                rel,
            )

    def test_panels_do_not_apply_unexpanded_var(self):
        for rel in PANEL_FILES:
            source = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn('setStyleSheet("var(--', source, rel)
            self.assertNotIn("setStyleSheet(f\"var(--", source, rel)


if __name__ == "__main__":
    unittest.main()
