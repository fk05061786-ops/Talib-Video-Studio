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
    "timecode-bg": "#101810",
    "timecode-fg": "#5ce65c",
    "accent-blue": "#2680eb",
    "danger": "#e05a4e",
    "track-video": "#2d4a68",
    "track-audio": "#20503c",
    "selected": "#2680eb",
}


def expand(text: str) -> str:
    """Replace ``var(--token)`` references with literal palette colors."""
    for name, value in PALETTE.items():
        text = text.replace(f"var(--{name})", value)
    return text
