"""Palette tokens for Qt stylesheets.

Qt's style-sheet syntax has no CSS custom properties, so ``var(--token)``
references are expanded to literal colors before a sheet is applied.
"""

from __future__ import annotations

PALETTE = {
    "bg-dark": "#141414",
    "bg-mid": "#1e1e1e",
    "bg-light": "#252525",
    "border-dark": "#333333",
    "border-mid": "#3d3d3d",
    "text-primary": "#e0e0e0",
    "text-secondary": "#a0a0a0",
    "panel-header-fg": "#ffffff",
    "timecode-bg": "#101810",
    "timecode-fg": "#5ce65c",
    "accent-blue": "#4a90e2",
}


def expand(text: str) -> str:
    """Replace ``var(--token)`` references with literal palette colors."""
    for name, value in PALETTE.items():
        text = text.replace(f"var(--{name})", value)
    return text
