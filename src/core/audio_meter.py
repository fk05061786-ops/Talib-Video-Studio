"""Qt-free master audio meter level computation (Phase 2, Step 2.4).

The level is the loudest audible clip's waveform peak at the playhead,
with the clip gain applied. Waveform peaks stored on timeline clips are
normalized per clip (see ``src.core.audio.pcm_to_peaks``), so this value
is a relative peak at the playhead, not an absolute programme loudness.
Live playback levels come from the preview engine's decoded PCM instead
(see ``PreviewEngine._pump_audio``); this helper covers the paused /
scrubbing state. No data is invented: no audible clip means silence.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional

from src.core.audio_mixer import db_to_linear, normalize_audio_settings


@dataclass(frozen=True)
class MeterLevel:
    """Peak level at the playhead; ``peak_db`` is ``None`` when silent."""

    peak_linear: float = 0.0
    peak_db: Optional[float] = None
    audible_clips: int = 0


def linear_to_dbfs(linear: float) -> Optional[float]:
    """Convert a linear amplitude to dBFS; silence returns ``None``."""
    if linear <= 0.0 or not math.isfinite(linear):
        return None
    return 20.0 * math.log10(linear)


def _clip_gain(clip: Mapping[str, Any]) -> float:
    """Linear gain for a clip dict (nested audio settings win)."""
    audio = clip.get("audio")
    if isinstance(audio, Mapping) or audio is not None:
        try:
            settings = normalize_audio_settings(audio)
        except Exception:
            settings = None
        if settings is not None:
            if settings.mute:
                return 0.0
            return db_to_linear(settings.gain_db)
    gain_db = clip.get("gain_db")
    if gain_db is not None:
        try:
            return db_to_linear(float(gain_db))
        except (TypeError, ValueError):
            return 1.0
    volume = clip.get("volume", 1.0)
    try:
        return max(0.0, float(volume))
    except (TypeError, ValueError):
        return 1.0


def _peak_at(waveform: Any, fraction: float) -> float:
    """Waveform peak near ``fraction`` of the clip (neighbour buckets)."""
    if not waveform:
        return 0.0
    try:
        values = [max(0.0, float(value)) for value in waveform]
    except (TypeError, ValueError):
        return 0.0
    if not values:
        return 0.0
    clamped = min(max(fraction, 0.0), 1.0)
    index = min(len(values) - 1, int(clamped * len(values)))
    lo = max(0, index - 1)
    hi = min(len(values), index + 2)
    return max(values[lo:hi])


def compute_meter_level(
    clips: Iterable[Mapping[str, Any]],
    *,
    muted_tracks: Iterable[int] = (),
    solo_tracks: Iterable[int] = (),
    position_ms: int = 0,
) -> MeterLevel:
    """Return the master peak at ``position_ms``.

    A clip is audible when it overlaps the playhead, its track is not
    muted, and — while any track is soloed — its track is soloed. The
    master peak is the maximum (not the sum) of the audible clips'
    waveform peaks after clip gain, which mirrors a peak-hold reading
    without double-counting paired video/audio clips.
    """
    muted = {int(track) for track in muted_tracks}
    solo = {int(track) for track in solo_tracks}
    position = max(0, int(position_ms))
    peak = 0.0
    audible = 0
    for clip in clips:
        try:
            track = int(clip.get("track_index", 0))
            start = int(clip.get("start", 0))
            duration = int(clip.get("duration", 0))
        except (TypeError, ValueError, AttributeError):
            continue
        if duration <= 0 or not (start <= position < start + duration):
            continue
        if track in muted:
            continue
        if solo and track not in solo:
            continue
        gain = _clip_gain(clip)
        if gain <= 0.0:
            continue
        audible += 1
        fraction = (position - start) / duration
        peak = max(peak, _peak_at(clip.get("waveform"), fraction) * gain)
    peak = max(0.0, peak)
    return MeterLevel(
        peak_linear=peak,
        peak_db=linear_to_dbfs(peak),
        audible_clips=audible,
    )


__all__ = ["MeterLevel", "compute_meter_level", "linear_to_dbfs"]
