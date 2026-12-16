"""Qt-free keyframe evaluation and parameter interpolation for Talib Video Studio.

Provides parameter keyframing data structures and deterministic interpolation
helpers (linear, hold/step, smoothstep, ease-in, ease-out) without any Qt dependency.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, List, Optional, Tuple


@dataclass(frozen=True)
class Keyframe:
    """A single keyframe at a specific timestamp in milliseconds."""

    time_ms: int
    value: float
    interpolation: str = "linear"  # "linear", "hold", "ease_in", "ease_out", "smoothstep"


def _smoothstep(t: float) -> float:
    """Standard smoothstep interpolation t in [0, 1]."""
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def _ease_in(t: float) -> float:
    """Quadratic ease-in interpolation t in [0, 1]."""
    t = max(0.0, min(1.0, t))
    return t * t


def _ease_out(t: float) -> float:
    """Quadratic ease-out interpolation t in [0, 1]."""
    t = max(0.0, min(1.0, t))
    return t * (2.0 - t)


def interpolate_keyframe_pair(
    k1: Keyframe, k2: Keyframe, time_ms: int
) -> float:
    """Interpolate between two keyframes k1 and k2 at time_ms."""
    if k1.time_ms == k2.time_ms:
        return k2.value

    if time_ms <= k1.time_ms:
        return k1.value
    if time_ms >= k2.time_ms:
        return k2.value

    # Normalize t into [0, 1]
    t = (time_ms - k1.time_ms) / float(k2.time_ms - k1.time_ms)

    interp_type = k1.interpolation.lower()

    if interp_type == "hold" or interp_type == "step":
        return k1.value
    elif interp_type == "ease_in":
        factor = _ease_in(t)
    elif interp_type == "ease_out":
        factor = _ease_out(t)
    elif interp_type == "smoothstep":
        factor = _smoothstep(t)
    else:  # default to linear
        factor = t

    return k1.value + (k2.value - k1.value) * factor


@dataclass
class KeyframeTrack:
    """A collection of keyframes for a single parameter over time."""

    name: str = "parameter"
    default_value: float = 0.0
    keyframes: List[Keyframe] = field(default_factory=list)

    def add_keyframe(
        self, time_ms: int, value: float, interpolation: str = "linear"
    ) -> None:
        """Add or update a keyframe at time_ms, keeping keyframes sorted."""
        # Replace existing keyframe at same time if present
        self.keyframes = [k for k in self.keyframes if k.time_ms != time_ms]
        kf = Keyframe(
            time_ms=int(time_ms),
            value=float(value),
            interpolation=str(interpolation),
        )
        self.keyframes.append(kf)
        self.keyframes.sort(key=lambda k: k.time_ms)

    def remove_keyframe_at(self, time_ms: int) -> bool:
        """Remove keyframe at exactly time_ms. Returns True if found & removed."""
        original_count = len(self.keyframes)
        self.keyframes = [k for k in self.keyframes if k.time_ms != time_ms]
        return len(self.keyframes) < original_count

    def evaluate(self, time_ms: int) -> float:
        """Evaluate parameter value at time_ms."""
        if not self.keyframes:
            return self.default_value

        # Time before or at first keyframe
        if time_ms <= self.keyframes[0].time_ms:
            return self.keyframes[0].value

        # Time at or after last keyframe
        if time_ms >= self.keyframes[-1].time_ms:
            return self.keyframes[-1].value

        # Find enclosing pair
        for i in range(len(self.keyframes) - 1):
            k1 = self.keyframes[i]
            k2 = self.keyframes[i + 1]
            if k1.time_ms <= time_ms <= k2.time_ms:
                return interpolate_keyframe_pair(k1, k2, time_ms)

        return self.default_value


def keyframe_entries(data: Any, param: str) -> List[Keyframe]:
    """Parse raw keyframe data for *param* into sorted ``Keyframe`` objects.

    Accepts the persisted schema ``{param: [{time_ms, value, interpolation}]}``
    as well as already-built ``Keyframe`` objects. Malformed entries are
    skipped so a hand-edited ``.tvs`` cannot break rendering.
    """
    raw = (data or {}).get(param) if isinstance(data, dict) else data
    out: List[Keyframe] = []
    for entry in raw or ():
        try:
            if isinstance(entry, Keyframe):
                out.append(entry)
            elif isinstance(entry, dict):
                out.append(
                    Keyframe(
                        time_ms=max(0, int(entry["time_ms"])),
                        value=float(entry["value"]),
                        interpolation=str(entry.get("interpolation", "linear")),
                    )
                )
        except (KeyError, TypeError, ValueError):
            continue
    out.sort(key=lambda k: k.time_ms)
    # De-duplicate identical times (last wins, matching add_keyframe).
    deduped: List[Keyframe] = []
    for kf in out:
        if deduped and deduped[-1].time_ms == kf.time_ms:
            deduped[-1] = kf
        else:
            deduped.append(kf)
    return deduped


def _num_text(value: float) -> str:
    return f"{float(value):.6f}"


def keyframe_expression(
    entries: Any,
    var: str = "t",
    offset: float = 0.0,
    rate: float = 1.0,
    escape_commas: bool = False,
) -> Optional[str]:
    """Build an FFmpeg expression evaluating keyframed *value* over time.

    ``local_sec = var * rate + offset`` is the clip-local time in seconds
    (keyframe ``time_ms`` are clip-local). The result uses a clip-sum form
    ``v0 + Σ (v1-v0)·f(u)`` with ``u = clip((local-s0)/(s1-s0), 0, 1)`` and
    ``f`` matching :func:`interpolate_keyframe_pair` for the segment-start
    keyframe's interpolation (hold/step jumps at the segment end). Returns
    ``None`` when there are no entries; a single entry is a constant.
    """
    items: List[Keyframe] = []
    for entry in entries or ():
        if isinstance(entry, Keyframe):
            items.append(entry)
        elif isinstance(entry, dict):
            try:
                items.append(
                    Keyframe(
                        time_ms=int(entry["time_ms"]),
                        value=float(entry["value"]),
                        interpolation=str(entry.get("interpolation", "linear")),
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue
    if not items:
        return None
    items.sort(key=lambda k: k.time_ms)
    if len(items) == 1:
        return _num_text(items[0].value)
    local = f"({var}*{_num_text(rate)}{float(offset):+.6f})"
    parts: List[str] = [_num_text(items[0].value)]
    for first, second in zip(items, items[1:]):
        delta = second.value - first.value
        if delta == 0.0:
            continue
        s0 = first.time_ms / 1000.0
        s1 = second.time_ms / 1000.0
        interp = str(first.interpolation or "linear").lower()
        if interp in ("hold", "step"):
            factor = f"if(lt({local},{_num_text(s1)}),0,1)"
        else:
            span = max(1e-9, s1 - s0)
            u = f"clip(({local}-{_num_text(s0)})/{_num_text(span)},0,1)"
            if interp == "ease_in":
                factor = f"({u})*({u})"
            elif interp == "ease_out":
                factor = f"({u})*(2-({u}))"
            elif interp == "smoothstep":
                factor = f"({u})*({u})*(3-2*({u}))"
            else:
                factor = u
        parts.append(f"+({_num_text(delta)})*({factor})")
    expr = "".join(parts)
    if escape_commas:
        expr = expr.replace(",", r"\,")
    return expr
