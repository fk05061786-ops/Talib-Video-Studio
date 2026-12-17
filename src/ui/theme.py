"""Load and apply the Qt stylesheet for a theme (dark by default).

``theme.qss`` is written against ``var(--token)`` names; the tokens are
expanded from the selected palette in :mod:`src.ui.colors`. The spin/combo
arrow placeholders are replaced with bundle-absolute PNG paths because a
QSS-only arrow renders no glyph.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import QApplication

from src.ui import icons
from src.ui.colors import THEMES, active_theme, expand, set_active_theme
from src.utils.packaging import bundle_dir


def theme_qss_path() -> Path:
    """Return the bundled ``theme.qss`` location."""
    return bundle_dir() / "src" / "ui" / "theme.qss"


def load_theme_sheet(theme: Optional[str] = None) -> str:
    """Return the expanded stylesheet for *theme* (active theme by default)."""
    name = theme or active_theme()
    palette = THEMES.get(name)
    if palette is None:
        return ""
    path = theme_qss_path()
    if not path.is_file():
        return ""
    sheet = expand(path.read_text(encoding="utf-8"), palette)
    assets = path.parent / "assets"
    return sheet.replace(
        "__SPIN_UP__", (assets / "spin_up.png").as_posix()
    ).replace(
        "__SPIN_DOWN__", (assets / "spin_down.png").as_posix()
    )


def apply_theme(app: Optional[QApplication], theme: str) -> bool:
    """Apply *theme* to *app* and make it the active theme.

    Returns ``False`` (leaving the active theme untouched) when the theme
    is unknown or the stylesheet is unavailable.
    """
    sheet = load_theme_sheet(theme)
    if not sheet:
        return False
    set_active_theme(theme)
    if app is not None:
        app.setStyleSheet(sheet)
        icons.reapply_theme_icons(app)
    return True
