"""Text-overlay styling and FFmpeg ``drawtext`` helpers (no Qt dependency)."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional


POSITIONS: Dict[str, tuple[str, str]] = {
    "center": ("(w-text_w)/2", "(h-text_h)/2"),
    "top": ("(w-text_w)/2", "20"),
    "bottom": ("(w-text_w)/2", "h-text_h-20"),
    "top-left": ("20", "20"),
    "top-right": ("w-text_w-20", "20"),
    "bottom-left": ("20", "h-text_h-20"),
    "bottom-right": ("w-text_w-20", "h-text_h-20"),
}


@dataclass
class TextStyle:
    """Styling options for a single text overlay."""

    text: str = ""
    preset: str = "centered"
    position: str = "center"
    font: str = "Sans"
    size: int = 48
    color: str = "white"
    bold: bool = False
    outline: int = 0
    outline_color: str = "black"
    box: bool = False
    box_color: str = "black@0.5"
    start_sec: Optional[float] = None
    end_sec: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "preset": self.preset,
            "position": self.position,
            "font": self.font,
            "size": self.size,
            "color": self.color,
            "bold": self.bold,
            "outline": self.outline,
            "outline_color": self.outline_color,
            "box": self.box,
            "box_color": self.box_color,
            "start_sec": self.start_sec,
            "end_sec": self.end_sec,
        }


TEXT_PRESETS: Dict[str, Dict[str, Any]] = {
    "centered": {"position": "center", "size": 48, "color": "white"},
    "lower_third": {
        "position": "bottom-left",
        "size": 36,
        "color": "white",
        "box": True,
        "outline": 1,
    },
    "title": {
        "position": "center",
        "size": 72,
        "color": "white",
        "bold": True,
        "outline": 2,
    },
}


def style_from_preset(
    name: str, text: str = "", **overrides: Any
) -> TextStyle:
    """Create a :class:`TextStyle` from a named preset and overrides."""
    values: Dict[str, Any] = {"preset": name, "text": text}
    values.update(TEXT_PRESETS.get(name, TEXT_PRESETS["centered"]))
    values.update(overrides)
    allowed = TextStyle().__dict__
    return TextStyle(**{k: v for k, v in values.items() if k in allowed})


def escape_drawtext(text: str) -> str:
    """Escape characters that FFmpeg's drawtext filter treats specially."""
    return (
        str(text)
        .replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace(":", "\\:")
        .replace(",", "\\,")
    )


_FONT_FAMILIES: Dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "sans": (
        (
            "arial.ttf",
            "segoeui.ttf",
            "tahoma.ttf",
            "verdana.ttf",
            "calibri.ttf",
            "DejaVuSans.ttf",
            "LiberationSans-Regular.ttf",
            "NotoSans-Regular.ttf",
        ),
        (
            "arialbd.ttf",
            "segoeuib.ttf",
            "tahomabd.ttf",
            "verdanab.ttf",
            "calibrib.ttf",
            "DejaVuSans-Bold.ttf",
            "LiberationSans-Bold.ttf",
            "NotoSans-Bold.ttf",
        ),
    ),
    "serif": (
        (
            "times.ttf",
            "georgia.ttf",
            "DejaVuSerif.ttf",
            "LiberationSerif-Regular.ttf",
            "NotoSerif-Regular.ttf",
        ),
        (
            "timesbd.ttf",
            "georgiab.ttf",
            "DejaVuSerif-Bold.ttf",
            "LiberationSerif-Bold.ttf",
            "NotoSerif-Bold.ttf",
        ),
    ),
    "mono": (
        (
            "consola.ttf",
            "cour.ttf",
            "lucon.ttf",
            "DejaVuSansMono.ttf",
            "LiberationMono-Regular.ttf",
            "NotoSansMono-Regular.ttf",
        ),
        (
            "consolab.ttf",
            "courbd.ttf",
            "luconb.ttf",
            "DejaVuSansMono-Bold.ttf",
            "LiberationMono-Bold.ttf",
            "NotoSansMono-Bold.ttf",
        ),
    ),
}


def _font_directories() -> tuple[Path, ...]:
    """Return plausible system font directories for this platform."""
    directories: list[Path] = []
    if os.name == "nt":
        windows = Path(os.environ.get("WINDIR", r"C:\Windows"))
        directories.extend((windows / "Fonts",))
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            directories.append(
                Path(local_app_data) / "Microsoft" / "Windows" / "Fonts"
            )
    elif sys.platform == "darwin":
        directories.extend(
            (
                Path("/System/Library/Fonts"),
                Path("/System/Library/Fonts/Supplemental"),
                Path("/Library/Fonts"),
                Path.home() / "Library" / "Fonts",
            )
        )
    else:
        directories.extend(
            (
                Path("/usr/share/fonts"),
                Path("/usr/local/share/fonts"),
                Path.home() / ".local" / "share" / "fonts",
                Path.home() / ".fonts",
            )
        )

    unique: list[Path] = []
    for directory in directories:
        if directory.is_dir() and directory not in unique:
            unique.append(directory)
    return tuple(unique)


def _font_candidates(font: str, bold: bool) -> tuple[str, ...]:
    requested = (font or "").strip()
    key = requested.casefold()
    if any(token in key for token in ("mono", "courier", "consol")):
        family = "mono"
    elif any(token in key for token in ("serif", "times", "georgia")):
        family = "serif"
    else:
        family = "sans"

    regular, bold_names = _FONT_FAMILIES[family]
    names: list[str] = []
    if requested and not requested.startswith(("/", "\\")):
        raw_name = Path(requested).name
        if "." not in raw_name:
            raw_name += ".ttf"
        names.append(raw_name)
    names.extend(bold_names if bold else regular)
    # A missing bold face should still render with the regular family.
    if bold:
        names.extend(regular)
    # Last resort: any family that is commonly present on the platform.
    for fallback in ("sans", "serif", "mono"):
        names.extend(_FONT_FAMILIES[fallback][0])
    return tuple(dict.fromkeys(names))


@lru_cache(maxsize=64)
def resolve_fontfile(font: str = "", bold: bool = False) -> Optional[str]:
    """Resolve a font name or path to a real font file for ``drawtext``.

    FFmpeg's Windows builds often ship without a working Fontconfig default,
    so ``drawtext`` must receive an explicit ``fontfile``.  ``TALIB_FONT_FILE``
    can be set to override resolution with a known font.
    """
    requested = os.environ.get("TALIB_FONT_FILE", "").strip() or (font or "").strip()
    if requested:
        direct = Path(requested).expanduser()
        try:
            if direct.is_file():
                return str(direct.resolve())
        except OSError:
            pass

    for directory in _font_directories():
        for name in _font_candidates(requested, bold):
            candidate = directory / name
            if candidate.is_file():
                return str(candidate)
    return None


def _escape_fontfile(path: str) -> str:
    """Escape a font path for use as one ``drawtext`` option value."""
    return (
        path.replace("\\", "/")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace(",", "\\,")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace(";", "\\;")
    )


def build_drawtext(style: TextStyle) -> str:
    """Build a complete ``drawtext`` video-filter string."""
    x, y = POSITIONS.get(style.position, POSITIONS["center"])
    parts = [
        f"text='{escape_drawtext(style.text)}'",
        f"fontcolor={style.color}",
        f"fontsize={max(1, int(style.size))}",
        f"x={x}",
        f"y={y}",
    ]
    fontfile = resolve_fontfile(style.font, style.bold)
    if fontfile:
        # Quote the option value: FFmpeg then accepts the escaped drive colon
        # (``C\:/...``) without treating the path as a new filter option.
        parts.insert(1, f"fontfile='{_escape_fontfile(fontfile)}'")
    if style.bold:
        # shortcut: FFmpeg drawtext has no fontweight option; stripped when
        # building the command. Upgrade to a bold fontfile when required.
        parts.append("fontweight=bold")
    if style.outline > 0:
        parts.extend(
            (f"borderw={int(style.outline)}", f"bordercolor={style.outline_color}")
        )
    if style.box:
        parts.extend(("box=1", f"boxcolor={style.box_color}", "boxborderw=6"))
    if (
        style.start_sec is not None
        and style.end_sec is not None
        and style.end_sec > style.start_sec
    ):
        parts.append(
            f"enable='between(t,{max(0.0, style.start_sec):.3f},"
            f"{max(0.0, style.end_sec):.3f})'"
        )
    return "drawtext=" + ":".join(parts)


def strip_fontweight(filter_text: str) -> str:
    """Remove the non-FFmpeg ``fontweight=bold`` token from a drawtext filter.

    FFmpeg's drawtext has no ``fontweight`` option; ``build_drawtext`` emits
    it as a marker for bold, which must be stripped before running FFmpeg.
    """
    return (
        filter_text.replace(":fontweight=bold", "")
        .replace("fontweight=bold:", "")
        .replace("fontweight=bold", "")
    )


def style_from_dict(data: Dict[str, Any]) -> TextStyle:
    """Build a style from a settings dict, tolerating unknown keys."""
    base = TextStyle()
    known = set(base.__dict__)
    return replace(base, **{k: v for k, v in data.items() if k in known})
