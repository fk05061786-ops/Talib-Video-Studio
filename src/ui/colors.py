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
}


def expand(text: str) -> str:
    """Replace ``var(--token)`` references with literal palette colors."""
    for name, value in PALETTE.items():
        text = text.replace(f"var(--{name})", value)
    return text
