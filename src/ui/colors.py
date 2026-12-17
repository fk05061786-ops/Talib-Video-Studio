"""Palette tokens for Qt stylesheets.

Qt's style-sheet syntax has no CSS custom properties, so ``var(--token)``
references are expanded to literal colors before a sheet is applied.
"""

from __future__ import annotations

PALETTE = {
    # Premiere Pro-like dark NLE palette (THEME_PLAN.md phase 1).
    "bg-dark": "#1f1f1f",
    "bg-mid": "#232323",
    "bg-light": "#2a2a2a",
    "border-dark": "#3a3a3a",
    "border-mid": "#3d3d3d",
    "text-primary": "#e6e6e6",
    "text-secondary": "#9a9a9a",
    "panel-header-fg": "#ffffff",
    # Phase 1 (PREMIERE_PRO_UI_PLAN D3/G1): Premiere timecode digits are
    # light/white on a near-black readout, not green.
    "timecode-bg": "#101010",
    "timecode-fg": "#e6e6e6",
    "accent-blue": "#2680eb",
    "danger": "#e05a4e",
    "track-video": "#2d4a68",
    "track-audio": "#20503c",
    "selected": "#2680eb",
    # Phase 1 panel-tab / dock title tokens (G2).
    "panel-tab-bg": "#232323",
    "panel-tab-active-fg": "#e6e6e6",
    "panel-header-bg": "#2a2a2a",
    # Phase 1 control-state tokens (G10/G15): former literals in theme.qss.
    "splitter-bg": "#101010",
    "splitter-hover": "#2680eb",
    "scrollbar-thumb": "#4a4a4a",
    "disabled-fg": "#666666",
    "checked-bg": "#2f5f8f",
    "hover-bg": "#3a3a3a",
    "separator-bg": "#101010",
    # Phase 1 status/semantic tokens (Step 1.2): behaviour unchanged.
    "status-dirty": "#f0c674",
    "status-timeline": "#9fb3c8",
    "status-ffmpeg": "#7fa6c9",
    "status-ok": "#2ecc71",
    # Phase 2 master audio meter scale (green is correct here, D3).
    "meter-green": "#2ecc71",
    "meter-yellow": "#f0c674",
    "meter-red": "#e05a4e",
    # Premium Phase 1 semantic layer (additive; existing tokens above are
    # frozen so saved workspaces/themes/tests keep rendering identically).
    # Surfaces map 1:1 onto the bg-* steps unless noted, so adopting a
    # surface token in QSS is a no-visual-change rename by default.
    "surface-0": "#191919",  # deepest inset (below bg-dark)
    "surface-1": "#1f1f1f",  # == bg-dark: window / dock body
    "surface-2": "#232323",  # == bg-mid: panels, toolbar, dock titles
    "surface-3": "#2a2a2a",  # == bg-light: raised controls, inputs
    "surface-4": "#333333",  # raised hover lift (new)
    "border-subtle": "#2e2e2e",  # hairline between surface steps (new)
    "border-strong": "#4a4a4a",  # == scrollbar-thumb
    "border-focus": "#2680eb",  # == accent-blue, keyboard focus ring
    "toolbar-bg": "#232323",  # == bg-mid
    "dock-title-bg": "#232323",  # == panel-tab-bg
    "text-tertiary": "#7d7d7d",  # hints/captions: secondary -> disabled
    "accent-hover": "#3d8bff",
    "accent-pressed": "#1a66cc",
    "selected-soft": "#2f5f8f",  # == checked-bg: soft selection fill
    "input-bg": "#2a2a2a",  # == bg-light
    "input-bg-focus": "#232323",  # == bg-mid, paired with border-focus
    "success": "#2ecc71",  # == status-ok
    "warning": "#f0c674",  # == status-dirty
    "track-video-selected": "#3a6188",  # == track-video lightened
    "track-audio-selected": "#296a4f",  # == track-audio lightened
    # Paint-only tokens (QPainter/QColor, NOT QSS -- Qt parses these
    # 8-digit strings as #AARRGGBB). Former literals: QColor(20,20,20,170)
    # in timeline hidden-track wash, QColor(255,255,255,45) transition wash.
    "clip-hidden-overlay": "#AA141414",
    "transition-wash": "#2DFFFFFF",
    "preview-black": "#0a0a0a",  # == former QColor(10, 10, 10) fill
    # Phase 4 (light theme): overlay text/background and menu selection
    # foreground. Dark values keep the former literals exactly.
    "overlay-bg": "rgba(0, 0, 0, 140)",
    "overlay-fg": "#e6e6e6",  # == text-primary in dark
    "menu-selected-fg": "#e6e6e6",  # == text-primary in dark
}


# Light theme (Phase 4): same key set as PALETTE so theme.qss expands
# completely against either palette. Values are chosen for the same
# Premiere-like NLE hierarchy on a light gray chrome: raised controls and
# inputs are white, borders step down in gray, text is near-black, and the
# accent/selection fills stay dark enough for white label text.
LIGHT_PALETTE = {
    "bg-dark": "#e9e9e9",  # timeline canvas / graphics views
    "bg-mid": "#f5f5f5",  # panels and lists
    "bg-light": "#ffffff",  # raised controls, inputs, indicators
    "border-dark": "#c9c9c9",
    "border-mid": "#b5b5b5",
    "text-primary": "#1f1f1f",
    "text-secondary": "#5c5c5c",
    "panel-header-fg": "#ffffff",  # text on accent fills
    "timecode-bg": "#101010",  # readout stays near-black in both themes
    "timecode-fg": "#e6e6e6",
    "accent-blue": "#2680eb",
    "danger": "#c0392b",
    "track-video": "#4a7aa8",
    "track-audio": "#3d7a5f",
    "selected": "#2680eb",
    "panel-tab-bg": "#efefef",
    "panel-tab-active-fg": "#1f1f1f",
    "panel-header-bg": "#ececec",
    "splitter-bg": "#dcdcdc",
    "splitter-hover": "#2680eb",
    "scrollbar-thumb": "#b8b8b8",
    "disabled-fg": "#a3a3a3",
    "checked-bg": "#2f5f8f",
    "hover-bg": "#e0e0e0",
    "separator-bg": "#dcdcdc",
    "status-dirty": "#a66a00",
    "status-timeline": "#4a6a85",
    "status-ffmpeg": "#3a6ea5",
    "status-ok": "#1e8e4e",
    "meter-green": "#2ecc71",
    "meter-yellow": "#f0c674",
    "meter-red": "#e05a4e",
    "surface-0": "#dcdcdc",
    "surface-1": "#f2f2f2",
    "surface-2": "#f7f7f7",
    "surface-3": "#ffffff",
    "surface-4": "#ececec",
    "border-subtle": "#d6d6d6",
    "border-strong": "#a8a8a8",
    "border-focus": "#2680eb",
    "toolbar-bg": "#f7f7f7",
    "dock-title-bg": "#f7f7f7",
    "text-tertiary": "#767676",
    "accent-hover": "#1a6fd4",
    "accent-pressed": "#14559f",
    "selected-soft": "#2f5f8f",
    "input-bg": "#ffffff",
    "input-bg-focus": "#fafafa",
    "success": "#1e8e4e",
    "warning": "#a66a00",
    "track-video-selected": "#5b8ab5",
    "track-audio-selected": "#4d8b70",
    "clip-hidden-overlay": "#AAFFFFFF",
    "transition-wash": "#2D000000",
    "preview-black": "#0a0a0a",
    "overlay-bg": "rgba(0, 0, 0, 150)",
    "overlay-fg": "#ffffff",
    "menu-selected-fg": "#ffffff",
}

THEMES = {"dark": PALETTE, "light": LIGHT_PALETTE}
DEFAULT_THEME = "dark"
_active_theme = DEFAULT_THEME


def theme_names():
    """Return the available theme names."""
    return tuple(THEMES)


def active_theme() -> str:
    """Return the currently selected theme name."""
    return _active_theme


def active_palette():
    """Return the palette of the currently selected theme."""
    return THEMES[_active_theme]


def set_active_theme(name: str) -> None:
    """Select the theme used by :func:`active_palette` (raises if unknown)."""
    global _active_theme
    if name not in THEMES:
        raise ValueError(f"unknown theme: {name!r}")
    _active_theme = name


def expand(text: str, palette=None) -> str:
    """Replace ``var(--token)`` references with literal palette colors.

    Defaults to the dark palette so existing callers keep their output
    regardless of the active theme; pass ``palette`` (or
    ``active_palette()``) to expand against another theme.
    """
    colors = PALETTE if palette is None else palette
    for name, value in colors.items():
        text = text.replace(f"var(--{name})", value)
    return text
