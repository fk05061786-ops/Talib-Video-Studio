"""Frame-accurate timecode helpers for monitor playback and scrubbing.

This module is intentionally free of Qt imports so the timing logic can be
unit-tested on a headless machine without PySide6 or a display.
"""

from __future__ import annotations


def ms_to_frames(ms: int, fps: float) -> int:
    """Convert a millisecond position to the nearest frame index."""
    return int(round((ms / 1000.0) * fps))


def frames_to_ms(frames: int, fps: float) -> int:
    """Convert a frame index back to a millisecond position."""
    if fps <= 0:
        return 0
    return int(round((frames / fps) * 1000.0))


def step_frames(ms: int, delta_frames: int, fps: float) -> int:
    """Return the position *delta_frames* frames before/after *ms*."""
    return frames_to_ms(ms_to_frames(ms, fps) + delta_frames, fps)


def step_position(ms: int, delta_frames: int, fps: float, duration_ms: int = 0) -> int:
    """Step by whole frames, clamped to ``[0, duration_ms]`` when known."""
    target = max(0, step_frames(ms, delta_frames, fps))
    if duration_ms > 0:
        target = min(target, duration_ms)
    return target


def format_timecode(ms: int, fps: float = 30.0) -> str:
    """Format *ms* as a frame-accurate ``HH:MM:SS:FF`` timecode."""
    frames_per_sec = max(1, int(round(fps)))
    total_frames = ms_to_frames(ms, fps)
    frames_per_min = frames_per_sec * 60
    frames_per_hour = frames_per_min * 60
    hours, remainder = divmod(total_frames, frames_per_hour)
    minutes, remainder = divmod(remainder, frames_per_min)
    seconds, frames = divmod(remainder, frames_per_sec)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}:{frames:02d}"


def parse_timecode(text, fps: float = 30.0):
    """Parse user-typed timecode into milliseconds, or ``None`` if invalid.

    Accepted forms (Premiere-style): ``HH:MM:SS:FF``, ``MM:SS:FF``,
    ``SS:FF``, or a plain number meaning seconds (``"2"``, ``"2.5"``).
    Colon forms require whole-number fields; minutes/seconds must be
    under 60 and the frame field under *fps*. Anything else (empty,
    negative, non-numeric, out-of-range) returns ``None``.
    """
    if text is None:
        return None
    raw = str(text).strip()
    if not raw:
        return None
    frames_per_sec = max(1, int(round(fps))) if fps and fps > 0 else 30
    if ":" not in raw:
        try:
            seconds = float(raw)
        except ValueError:
            return None
        if seconds < 0:
            return None
        return int(round(seconds * 1000.0))
    parts = raw.split(":")
    if len(parts) not in (2, 3, 4):
        return None
    values = []
    for part in parts:
        part = part.strip()
        if not part.isdigit():
            return None
        values.append(int(part))
    if len(values) == 2:
        hours = minutes = 0
        seconds, frames = values
    elif len(values) == 3:
        hours = 0
        minutes, seconds, frames = values
    else:
        hours, minutes, seconds, frames = values
    if frames >= frames_per_sec or seconds >= 60 or minutes >= 60:
        return None
    total_frames = ((hours * 60 + minutes) * 60 + seconds) * frames_per_sec + frames
    return frames_to_ms(total_frames, frames_per_sec)


#: Absolute shuttle rates (multiples of normal speed) used by J/K/L.
SHUTTLE_RATES = (1.0, 2.0, 4.0)
MAX_SHUTTLE_RATE = 4.0


def shuttle_rate_after(current: float, direction: int) -> float:
    """Next shuttle rate after pressing J (``direction < 0``) or L (``> 0``).

    Repeated presses accelerate 1x -> 2x -> 4x (clamped). Pressing the
    opposite direction restarts at 1x in that direction. ``direction``
    of 0 (K) stops the shuttle and returns 0.0.
    """
    if direction == 0:
        return 0.0
    try:
        current = float(current)
    except (TypeError, ValueError):
        current = 0.0
    sign = 1.0 if direction > 0 else -1.0
    if current == 0.0 or (current > 0) != (sign > 0):
        return sign * 1.0
    magnitude = abs(current)
    for rate in SHUTTLE_RATES:
        if magnitude < rate:
            return sign * rate
    return sign * MAX_SHUTTLE_RATE
