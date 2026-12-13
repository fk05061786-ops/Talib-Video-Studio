"""Transition helpers for timeline clips and export (no Qt dependency)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

# Phase W2 cinematic transition vocabulary. New kinds are literal FFmpeg
# ``xfade`` transition names (verified against FFmpeg 9.1); the legacy
# ``crossfade``/``dissolve`` kinds keep working for older ``.tvs`` files.
XFADE_TYPES: Tuple[str, ...] = (
    "fade",
    "fadeblack",
    "fadewhite",
    "wipeleft",
    "wiperight",
    "slideleft",
    "slideright",
    "smoothleft",
    "circleopen",
)
LEGACY_KINDS: Tuple[str, ...] = ("crossfade", "dissolve")
SUPPORTED_KINDS: Tuple[str, ...] = LEGACY_KINDS + XFADE_TYPES

# Kinds whose motion is a luminance/alpha blend, so the overlay fallback
# path (used for multi-track or partial chains) can approximate them with
# fade in/out. Spatial kinds (wipe/slide/smooth/circle) hard-cut there.
FADE_LIKE_KINDS: Tuple[str, ...] = (
    "crossfade",
    "dissolve",
    "fade",
    "fadeblack",
    "fadewhite",
)

# UI presets in display order: (label, stored kind). ``None`` kind means
# "no transition" (the default).
TRANSITION_PRESETS: Tuple[Tuple[str, Optional[str]], ...] = (
    ("None", None),
    ("Cross Dissolve", "fade"),
    ("Dip to Black", "fadeblack"),
    ("Dip to White", "fadewhite"),
    ("Wipe Left", "wipeleft"),
    ("Wipe Right", "wiperight"),
    ("Slide Left", "slideleft"),
    ("Slide Right", "slideright"),
    ("Smooth Left", "smoothleft"),
    ("Circle Open", "circleopen"),
)

_SHORT_LABELS: Dict[str, str] = {
    "crossfade": "XD",
    "fade": "XD",
    "dissolve": "DS",
    "fadeblack": "DB",
    "fadewhite": "DW",
    "wipeleft": "WL",
    "wiperight": "WR",
    "slideleft": "SL",
    "slideright": "SR",
    "smoothleft": "SM",
    "circleopen": "CO",
}


def xfade_type_for(kind: Any) -> Optional[str]:
    """Return the FFmpeg ``xfade`` type for a stored kind, or ``None``.

    Legacy ``crossfade`` maps to ``fade`` and ``dissolve`` to itself;
    Phase W2 kinds already are FFmpeg type names. Unknown kinds (including
    the bare word ``wipe``) are unsupported and return ``None``.
    """
    name = str(kind or "").strip().lower()
    if name == "crossfade":
        return "fade"
    if name == "dissolve":
        return "dissolve"
    if name in XFADE_TYPES:
        return name
    return None


def is_supported_transition(kind: Any) -> bool:
    """Whether *kind* is a known transition kind."""
    return xfade_type_for(kind) is not None


def transition_preset_label(kind: Any) -> str:
    """Display label for a stored kind (``"None"`` when unset/unknown)."""
    name = str(kind or "").strip().lower()
    for label, preset_kind in TRANSITION_PRESETS:
        if preset_kind is not None and preset_kind == name:
            return label
    if name == "crossfade":
        return "Cross Dissolve"
    if name == "dissolve":
        return "Dissolve"
    return "None"


def transition_short_label(kind: Any) -> str:
    """Two-letter badge code for a stored kind (timeline paint chips)."""
    return _SHORT_LABELS.get(str(kind or "").strip().lower(), "TR")


def safe_xfade_duration_ms(
    requested_ms: int,
    overlap_ms: int,
    first_duration_ms: int,
    second_duration_ms: int,
) -> int:
    """Clamp an xfade duration so FFmpeg can never error on it.

    The result is at most the requested duration, at most the clips'
    timeline overlap, and strictly below ``min(first, second)`` clip
    duration. Returns 0 when no positive safe duration exists.
    """
    requested = max(0, int(requested_ms))
    overlap = int(overlap_ms)
    if requested <= 0 or overlap <= 0:
        return 0
    cap = min(first_duration_ms, second_duration_ms) - 1
    return max(0, min(requested, overlap, cap))


@dataclass
class Transition:
    """A transition between two clips on the same track."""

    kind: str  # legacy "crossfade"/"dissolve" or an FFmpeg xfade type name
    duration_ms: int
    from_id: str
    to_id: str
    track_index: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "duration_ms": self.duration_ms,
            "from_id": self.from_id,
            "to_id": self.to_id,
            "track_index": self.track_index,
        }


def clip_range(clip: Any) -> tuple[int, int]:
    """Return ``(start_ms, end_ms)`` for a dict or dataclass clip."""
    if isinstance(clip, dict):
        start = int(clip.get("start", clip.get("start_ms", 0)))
        duration = int(clip.get("duration", clip.get("duration_ms", 0)))
    else:
        start = int(getattr(clip, "start_ms", 0))
        duration = int(getattr(clip, "duration_ms", 0))
    return start, start + duration


def overlap_ms(first: Any, second: Any) -> int:
    """Return the overlap of two clips in milliseconds (zero when disjoint)."""
    a_start, a_end = clip_range(first)
    b_start, b_end = clip_range(second)
    return max(0, min(a_end, b_end) - max(a_start, b_start))


def make_transition(
    first: Any,
    second: Any,
    max_duration_ms: int,
    kind: str = "crossfade",
) -> Optional[Transition]:
    """Build a transition capped by the clips' actual overlap."""
    if xfade_type_for(kind) is None:
        return None
    available = overlap_ms(first, second)
    duration = min(max(0, max_duration_ms), available)
    if duration <= 0:
        return None

    def get_id(clip: Any) -> str:
        if isinstance(clip, dict):
            return str(clip.get("id", ""))
        return str(getattr(clip, "id", ""))

    def get_track(clip: Any) -> int:
        if isinstance(clip, dict):
            return int(clip.get("track_index", 0))
        return int(getattr(clip, "track_index", 0))

    return Transition(kind, duration, get_id(first), get_id(second), get_track(first))


def transition_fade_map(
    transitions: Optional[Sequence[Dict[str, Any]]],
    kinds: Optional[Sequence[str]] = None,
) -> Dict[str, tuple[int, int]]:
    """Return ``{clip_id: (fade_in_ms, fade_out_ms)}`` for transitions.

    A transition fades the target clip in and the source clip out over the
    same duration, so the picture and the audio of a transition can share one
    source of truth. By default every supported kind is included (audio
    semantics); pass *kinds* to restrict (see :func:`video_transition_fade_map`).
    """
    allowed = set(kinds) if kinds is not None else None
    fades: Dict[str, tuple[int, int]] = {}
    for transition in transitions or ():
        kind = str(transition.get("kind", "crossfade")).strip().lower()
        if allowed is not None:
            if kind not in allowed:
                continue
        elif xfade_type_for(kind) is None:
            continue
        duration = max(0, int(transition.get("duration_ms", 0)))
        if duration <= 0:
            continue
        source = str(transition.get("from_id", ""))
        target = str(transition.get("to_id", ""))
        if source:
            fade_in, fade_out = fades.get(source, (0, 0))
            fades[source] = (fade_in, max(fade_out, duration))
        if target:
            fade_in, fade_out = fades.get(target, (0, 0))
            fades[target] = (max(fade_in, duration), fade_out)
    return fades


def video_transition_fade_map(
    transitions: Optional[Sequence[Dict[str, Any]]],
) -> Dict[str, tuple[int, int]]:
    """Fade map restricted to blend-like kinds (see ``FADE_LIKE_KINDS``).

    The overlay fallback path approximates those transitions with alpha
    fades; spatial kinds (wipe/slide/smooth/circle) hard-cut there instead.
    """
    return transition_fade_map(transitions, FADE_LIKE_KINDS)


def xfade_offsets(
    duration_ms: Sequence[int], transition_ms: Sequence[int]
) -> List[float]:
    """Return cumulative FFmpeg ``xfade`` offsets in seconds."""
    if len(transition_ms) != max(0, len(duration_ms) - 1):
        return []
    offsets: List[float] = []
    elapsed = 0
    for index, overlap in enumerate(transition_ms):
        elapsed += duration_ms[index]
        elapsed -= overlap
        offsets.append(max(0, elapsed) / 1000.0)
    return offsets
