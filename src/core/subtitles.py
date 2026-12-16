"""Qt-free subtitle cue data structures and validation.

Provides subtitle cue/caption data structures with time validation (start/end)
and helper methods for sorting, overlap checking, and lookup at any given time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class SubtitleCue:
    """A single subtitle cue with timing and text."""

    start_ms: int
    end_ms: int
    text: str
    speaker: Optional[str] = None
    style: Optional[str] = None

    def __post_init__(self) -> None:
        if self.start_ms < 0:
            raise ValueError("Start time cannot be negative.")
        if self.end_ms <= self.start_ms:
            raise ValueError("End time must be greater than start time.")
        if not self.text.strip():
            raise ValueError("Subtitle text cannot be empty.")


@dataclass
class SubtitleTrack:
    """A collection of subtitle cues, validated to be non-overlapping and sorted."""

    cues: List[SubtitleCue] = field(default_factory=list)

    def add_cue(self, cue: SubtitleCue) -> None:
        """Add a cue and re-sort, ensuring no overlaps."""
        if self.overlaps(cue.start_ms, cue.end_ms):
            raise ValueError(f"Cue {cue.start_ms}-{cue.end_ms} overlaps existing cues.")
        self.cues.append(cue)
        self.cues.sort(key=lambda c: c.start_ms)

    def overlaps(self, start_ms: int, end_ms: int) -> bool:
        """Return True if the given range overlaps any cue in the track."""
        for cue in self.cues:
            if start_ms < cue.end_ms and end_ms > cue.start_ms:
                return True
        return False

    def find_at(self, time_ms: int) -> Optional[SubtitleCue]:
        """Find the active cue at a given timestamp."""
        for cue in self.cues:
            if cue.start_ms <= time_ms < cue.end_ms:
                return cue
        return None

    def get_sorted(self) -> List[SubtitleCue]:
        """Return cues sorted by start time."""
        return sorted(self.cues, key=lambda c: c.start_ms)


def format_srt_time(ms: int) -> str:
    """Format milliseconds into SRT time format: HH:MM:SS,mmm."""
    seconds, milliseconds = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{milliseconds:03d}"


# ---------------------------------------------------------------------------
# Plain-dict cue storage (timeline/.tvs) and .srt import
# ---------------------------------------------------------------------------

CUE_POSITIONS = ("bottom", "center", "top")
CUE_COLORS = ("white", "yellow", "cyan", "green", "magenta", "red", "black")
DEFAULT_CUE_STYLE: Dict[str, Any] = {
    "font_size": 48,
    "color": "white",
    "position": "bottom",
}

_SRT_TIME = r"(\d{1,3}):(\d{2}):(\d{2})[,.](\d{1,3})"
_SRT_TIMING_RE = re.compile(rf"{_SRT_TIME}\s*-->\s*{_SRT_TIME}")
_SRT_TAG_RE = re.compile(r"<[^>]+>")


def _srt_ms(hours: str, minutes: str, seconds: str, millis: str) -> int:
    return (
        int(hours) * 3_600_000
        + int(minutes) * 60_000
        + int(seconds) * 1_000
        + int((millis + "000")[:3])
    )


def parse_srt(text: str) -> List[SubtitleCue]:
    """Parse SubRip (.srt) text into cues, skipping malformed blocks.

    Tolerates an optional numeric index line, ``,`` or ``.`` millisecond
    separators, multi-line cue text (joined with newlines) and inline
    ``<i>``/``<b>``-style tags (stripped).
    """
    cues: List[SubtitleCue] = []
    blocks = re.split(r"\r?\n\s*\r?\n", (text or "").strip())
    for block in blocks:
        lines = [line for line in block.splitlines() if line.strip()]
        timing_index = next(
            (i for i, line in enumerate(lines) if "-->" in line), None
        )
        if timing_index is None:
            continue
        match = _SRT_TIMING_RE.search(lines[timing_index])
        if match is None:
            continue
        groups = match.groups()
        start_ms = _srt_ms(*groups[:4])
        end_ms = _srt_ms(*groups[4:])
        cue_text = "\n".join(lines[timing_index + 1 :]).strip()
        cue_text = _SRT_TAG_RE.sub("", cue_text).strip()
        try:
            cues.append(SubtitleCue(start_ms, end_ms, cue_text))
        except ValueError:
            continue
    cues.sort(key=lambda c: c.start_ms)
    return cues


def normalize_cue_style(raw: Any) -> Dict[str, Any]:
    """Normalize a cue style mapping to ``{font_size, color, position}``."""
    style = dict(raw) if isinstance(raw, dict) else {}
    try:
        font_size = int(style.get("font_size", style.get("size", 48)))
    except (TypeError, ValueError):
        font_size = 48
    font_size = max(8, min(200, font_size))
    color = str(style.get("color") or "white").strip().lower() or "white"
    position = str(style.get("position") or "bottom").strip().lower()
    if position not in CUE_POSITIONS:
        position = "bottom"
    return {"font_size": font_size, "color": color, "position": position}


def normalize_cue_dict(data: Any) -> Optional[Dict[str, Any]]:
    """Normalize a raw cue mapping to timeline storage form.

    Storage form: ``{"start_ms", "end_ms", "text", "style": {...}}`` with
    style defaults applied. Returns ``None`` for malformed entries
    (missing/empty text, end not after start, negative start).
    """
    if not isinstance(data, dict):
        return None
    try:
        start_ms = int(data.get("start_ms", data.get("start", -1)))
        end_ms = int(data.get("end_ms", data.get("end", -1)))
    except (TypeError, ValueError):
        return None
    text = str(data.get("text", "") or "")
    if start_ms < 0 or end_ms <= start_ms or not text.strip():
        return None
    return {
        "start_ms": start_ms,
        "end_ms": end_ms,
        "text": text,
        "style": normalize_cue_style(data.get("style")),
    }


def cue_to_dict(cue: SubtitleCue) -> Dict[str, Any]:
    """Convert a :class:`SubtitleCue` to plain-dict storage form."""
    return {
        "start_ms": int(cue.start_ms),
        "end_ms": int(cue.end_ms),
        "text": cue.text,
        "style": dict(DEFAULT_CUE_STYLE),
    }


def normalize_cues(data: Any) -> List[Dict[str, Any]]:
    """Normalize an iterable of raw cue mappings, sorted by start time."""
    out: List[Dict[str, Any]] = []
    for entry in data or ():
        normalized = normalize_cue_dict(entry)
        if normalized is not None:
            out.append(normalized)
    out.sort(key=lambda c: c["start_ms"])
    return out
