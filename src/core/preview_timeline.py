"""Qt-free timeline-to-preview mapping for Talib Video Studio (Phase 3C M0).

This module converts an authoritative timeline frame index into the media
source frames that should be previewed. It uses the project's real frame math
(:mod:`src.core.timeline_ops`) and the real timeline snapshot model
(:class:`src.core.undo.TimelineState`). No Qt, FFmpeg process, or GUI state is
imported or used.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from src.core.timeline_ops import (
    frame_duration_ms,
    frame_from_ms,
    ms_from_frame,
)
from src.core.subtitles import normalize_cues
from src.core.undo import TimelineState

_SUPPORTED_TRANSITIONS = (
    "crossfade",
    "dissolve",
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


def _number(value: Any, default: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if result == result and abs(result) != float("inf") else default


def _fps(fps: float) -> float:
    rate = _number(fps, 30.0)
    return rate if rate > 0 else 30.0


def _text(value: Any, default: str = "") -> str:
    return str(value) if value is not None else default


def _int(value: Any, default: int = 0) -> int:
    return int(_number(value, default))


def _as_bool_value(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    return str(value)


@dataclass(frozen=True)
class PreviewPosition:
    """Authoritative preview position derived from a timeline frame index."""

    frame: int
    ms: int
    fps: float
    frame_ms: int


@dataclass(frozen=True)
class ClipMapping:
    """One active clip at a preview frame, mapped to its source media time."""

    id: str
    path: str
    track_index: int
    track_type: str
    start_ms: int
    duration_ms: int
    in_point_ms: int
    out_point_ms: int
    speed: float
    source_ms: int
    source_frame: int
    timeline_ms: int
    volume: float
    opacity: float
    hidden: bool
    pos_x: int = 0
    pos_y: int = 0
    scale: float = 1.0
    rotation: float = 0.0
    smooth_slowmo: bool = False
    denoise_enabled: bool = False
    denoise_strength: float = 50.0
    eq_bass_db: float = 0.0
    eq_mid_db: float = 0.0
    eq_treble_db: float = 0.0
    duck_under_dialogue: bool = False
    duck_amount_db: float = -12.0

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms


@dataclass(frozen=True)
class PreviewGap:
    """A timeline interval with no active video clip."""

    start_ms: int
    end_ms: int
    start_frame: int
    end_frame: int


@dataclass(frozen=True)
class TransitionMapping:
    """Progress of a transition at a preview frame."""

    from_id: str
    to_id: str
    track_index: int
    kind: str
    duration_ms: int
    progress: float
    from_active: bool
    to_active: bool


@dataclass(frozen=True)
class PreviewFrame:
    """Complete Qt-free mapping for one timeline frame."""

    position: PreviewPosition
    video_clips: Tuple[ClipMapping, ...]
    audio_clips: Tuple[ClipMapping, ...]
    transitions: Tuple[TransitionMapping, ...]
    gap: Optional[PreviewGap]
    warnings: Tuple[str, ...]
    cache_key: str
    revision: str
    mode: str


def position_from_frame(frame: int, fps: float) -> PreviewPosition:
    """Build a position from an authoritative frame index."""
    rate = _fps(fps)
    index = max(0, int(frame))
    return PreviewPosition(
        frame=index,
        ms=ms_from_frame(index, rate),
        fps=rate,
        frame_ms=max(1, int(round(frame_duration_ms(rate)))),
    )


def position_from_ms(position_ms: float, fps: float) -> PreviewPosition:
    """Quantize a timeline millisecond value and build a frame position."""
    rate = _fps(fps)
    return position_from_frame(frame_from_ms(position_ms, rate), rate)


def _state_clips(state: Any) -> List[Dict[str, Any]]:
    return [dict(clip) for clip in getattr(state, "clips", ()) or ()]


def _state_transitions(state: Any) -> List[Dict[str, Any]]:
    return [dict(item) for item in getattr(state, "transitions", ()) or ()]


def _track_set(value: Any) -> set[int]:
    return {_int(item) for item in (value or ())}


def normalize_preview_clips(
    state: Any,
    fps: float,
    track_types: Optional[Mapping[int, str]] = None,
    defaults: Optional[Mapping[str, Any]] = None,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Validate timeline clips using the sequence-renderer policy.

    The validation rules (missing media, muted tracks, invalid bounds, speed
    clamping and the duration/speed tolerance) mirror
    :func:`src.core.sequence_renderer.normalize_clips` without importing it,
    so this module stays Qt-free.
    """
    rate = _fps(fps)
    mapped_types = dict(track_types or {})
    effective_defaults = dict(defaults or {})
    muted = _track_set(getattr(state, "muted_tracks", ()))
    solo = _track_set(getattr(state, "solo_tracks", ()))
    hidden = _track_set(getattr(state, "hidden_tracks", ()))
    warnings: List[str] = []
    usable: List[Dict[str, Any]] = []

    for index, data in enumerate(_state_clips(state)):
        source = _text(data.get("path"))
        clip_id = _text(data.get("id"), f"clip_{index}")
        if not source or not Path(source).is_file():
            warnings.append(
                f"Skipped clip '{clip_id}': media not found ({source})"
            )
            continue

        track = _int(data.get("track_index", 0))
        if track in muted:
            warnings.append(f"Skipped clip '{clip_id}': track {track} is muted")
            continue
        if track in hidden:
            warnings.append(f"Skipped clip '{clip_id}': track {track} is hidden")
            continue
        if (
            solo
            and track not in solo
            and _text(mapped_types.get(track, "video"), "video") == "audio"
        ):
            warnings.append(
                f"Skipped clip '{clip_id}': track {track} is not soloed"
            )
            continue

        in_ms = max(0, _int(data.get("in_point_ms", 0)))
        out_ms = _int(data.get("out_point_ms", 0))
        duration_ms = _int(
            data.get("duration", data.get("duration_ms", 0))
        )
        if out_ms <= in_ms:
            out_ms = in_ms + max(1, duration_ms)
        if out_ms <= in_ms or duration_ms <= 0:
            warnings.append(
                f"Skipped clip '{clip_id}': invalid duration or in/out points"
            )
            continue

        speed = _number(
            data.get("speed", effective_defaults.get("speed", 1.0)), 1.0
        )
        if speed <= 0:
            warnings.append(
                f"Clip '{clip_id}': invalid speed {speed}, using 1.0"
            )
            speed = 1.0
        speed = max(0.25, min(4.0, speed))

        expected = (out_ms - in_ms) / speed
        if abs(expected - duration_ms) > max(50, duration_ms * 0.1):
            warnings.append(
                f"Clip '{clip_id}': duration {duration_ms} ms disagrees with "
                f"in/out and speed; using {int(expected)} ms"
            )
            duration_ms = int(expected)
        if duration_ms <= 0:
            warnings.append(
                f"Skipped clip '{clip_id}': invalid duration or in/out points"
            )
            continue

        start_ms = max(
            0, _int(data.get("start", data.get("start_ms", 0)))
        )
        track_type = _text(mapped_types.get(track, "video"), "video")
        text_style = data.get(
            "text_style", effective_defaults.get("text_style")
        )
        if text_style is None and data.get("text_overlay"):
            text_style = {"text": data["text_overlay"]}
        usable.append(
            {
                "id": clip_id,
                "path": source,
                "track_index": track,
                "track_type": track_type,
                "start_ms": start_ms,
                "duration_ms": duration_ms,
                "in_point_ms": in_ms,
                "out_point_ms": out_ms,
                "speed": speed,
                "volume": max(
                    0.0,
                    _number(
                        data.get(
                            "volume", effective_defaults.get("volume", 1.0)
                        ),
                        1.0,
                    ),
                ),
                "opacity": min(
                    1.0, max(0.0, _number(data.get("opacity", 1.0), 1.0))
                ),
                "pos_x": _int(data.get("pos_x", 0)),
                "pos_y": _int(data.get("pos_y", 0)),
                "scale": round(
                    min(
                        4.0,
                        max(
                            0.1,
                            _number(
                                data.get(
                                    "scale",
                                    effective_defaults.get("scale", 1.0),
                                ),
                                1.0,
                            ),
                        ),
                    ),
                    6,
                ),
                "rotation": round(
                    min(
                        360.0,
                        max(
                            -360.0,
                            _number(
                                data.get(
                                    "rotation",
                                    effective_defaults.get("rotation", 0.0),
                                ),
                                0.0,
                            ),
                        ),
                    ),
                    6,
                ),
                "text_style": _json_safe(text_style),
                "text_overlay": _text(data.get("text_overlay")),
                "grade": _json_safe(
                    data.get("grade", effective_defaults.get("grade"))
                ),
                "chroma": _json_safe(
                    data.get("chroma", effective_defaults.get("chroma"))
                ),
                "lut_path": _text(
                    data.get("lut_path", effective_defaults.get("lut_path"))
                ),
                "fade_in_ms": _int(data.get("fade_in_ms", 0)),
                "fade_out_ms": _int(data.get("fade_out_ms", 0)),
                "keyframes": _json_safe(
                    data.get("keyframes", effective_defaults.get("keyframes"))
                ),
                "source_fps": _number(data.get("fps", rate), rate),
                "smooth_slowmo": _as_bool_value(
                    data.get(
                        "smooth_slowmo",
                        effective_defaults.get("smooth_slowmo", False),
                    )
                ),
                "denoise_enabled": _as_bool_value(
                    data.get(
                        "denoise_enabled",
                        effective_defaults.get("denoise_enabled", False),
                    )
                ),
                "denoise_strength": max(
                    0.0,
                    min(
                        100.0,
                        _number(
                            data.get(
                                "denoise_strength",
                                effective_defaults.get(
                                    "denoise_strength", 50.0
                                ),
                            ),
                            50.0,
                        ),
                    ),
                ),
                "eq_bass_db": max(
                    -12.0,
                    min(
                        12.0,
                        _number(
                            data.get(
                                "eq_bass_db",
                                effective_defaults.get("eq_bass_db", 0.0),
                            ),
                            0.0,
                        ),
                    ),
                ),
                "eq_mid_db": max(
                    -12.0,
                    min(
                        12.0,
                        _number(
                            data.get(
                                "eq_mid_db",
                                effective_defaults.get("eq_mid_db", 0.0),
                            ),
                            0.0,
                        ),
                    ),
                ),
                "eq_treble_db": max(
                    -12.0,
                    min(
                        12.0,
                        _number(
                            data.get(
                                "eq_treble_db",
                                effective_defaults.get("eq_treble_db", 0.0),
                            ),
                            0.0,
                        ),
                    ),
                ),
                "duck_under_dialogue": _as_bool_value(
                    data.get(
                        "duck_under_dialogue",
                        effective_defaults.get(
                            "duck_under_dialogue", False
                        ),
                    )
                ),
                "duck_amount_db": max(
                    -24.0,
                    min(
                        0.0,
                        _number(
                            data.get(
                                "duck_amount_db",
                                effective_defaults.get(
                                    "duck_amount_db", -12.0
                                ),
                            ),
                            -12.0,
                        ),
                    ),
                ),
                "hidden": track in hidden,
                "fps": rate,
            }
        )

    usable.sort(key=lambda item: (item["track_index"], item["start_ms"], item["id"]))
    return usable, warnings


def _active_clips(
    clips: Sequence[Dict[str, Any]],
    position: PreviewPosition,
    track_type: str,
) -> List[Dict[str, Any]]:
    active = [
        clip
        for clip in clips
        if clip["track_type"] == track_type
        and clip["start_ms"] <= position.ms < clip["start_ms"] + clip["duration_ms"]
    ]
    return active


def _clip_mapping(
    clip: Dict[str, Any],
    position: PreviewPosition,
    warnings: Optional[List[str]] = None,
) -> ClipMapping:
    elapsed_ms = position.ms - clip["start_ms"]
    source_ms = clip["in_point_ms"] + int(round(elapsed_ms * clip["speed"]))
    last_frame = max(0, frame_from_ms(clip["out_point_ms"], position.fps) - 1)
    max_source_ms = ms_from_frame(last_frame, position.fps)
    while max_source_ms >= clip["out_point_ms"] and last_frame > 0:
        last_frame -= 1
        max_source_ms = ms_from_frame(last_frame, position.fps)
    max_source_ms = max(clip["in_point_ms"], max_source_ms)
    if source_ms > max_source_ms:
        if warnings is not None:
            warnings.append(
                f"Clip '{clip['id']}': source time clamped to out-point boundary"
            )
        source_ms = max_source_ms
    elif source_ms < clip["in_point_ms"]:
        if warnings is not None:
            warnings.append(
                f"Clip '{clip['id']}': source time clamped to in-point boundary"
            )
        source_ms = clip["in_point_ms"]
    return ClipMapping(
        id=clip["id"],
        path=clip["path"],
        track_index=clip["track_index"],
        track_type=clip["track_type"],
        start_ms=clip["start_ms"],
        duration_ms=clip["duration_ms"],
        in_point_ms=clip["in_point_ms"],
        out_point_ms=clip["out_point_ms"],
        speed=clip["speed"],
        source_ms=source_ms,
        source_frame=frame_from_ms(source_ms, position.fps),
        timeline_ms=position.ms,
        volume=clip["volume"],
        opacity=clip["opacity"],
        hidden=clip["hidden"],
        pos_x=int(clip.get("pos_x", 0)),
        pos_y=int(clip.get("pos_y", 0)),
        scale=float(clip.get("scale", 1.0)),
        rotation=float(clip.get("rotation", 0.0)),
        smooth_slowmo=_as_bool_value(clip.get("smooth_slowmo", False)),
        denoise_enabled=_as_bool_value(clip.get("denoise_enabled", False)),
        denoise_strength=max(
            0.0, min(100.0, _number(clip.get("denoise_strength", 50.0), 50.0))
        ),
        eq_bass_db=max(
            -12.0, min(12.0, _number(clip.get("eq_bass_db", 0.0), 0.0))
        ),
        eq_mid_db=max(
            -12.0, min(12.0, _number(clip.get("eq_mid_db", 0.0), 0.0))
        ),
        eq_treble_db=max(
            -12.0, min(12.0, _number(clip.get("eq_treble_db", 0.0), 0.0))
        ),
        duck_under_dialogue=_as_bool_value(
            clip.get("duck_under_dialogue", False)
        ),
        duck_amount_db=max(
            -24.0,
            min(0.0, _number(clip.get("duck_amount_db", -12.0), -12.0)),
        ),
    )


def _gaps_from_clips(
    clips: Sequence[Dict[str, Any]],
    rate: float,
) -> Tuple[PreviewGap, ...]:
    """Build gaps from already normalized clips."""
    intervals = sorted(
        (
            (clip["start_ms"], clip["start_ms"] + clip["duration_ms"])
            for clip in clips
            if clip["track_type"] != "audio"
        ),
        key=lambda pair: pair[0],
    )
    if not intervals:
        return ()

    merged: List[List[int]] = []
    for start, end in intervals:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])

    gaps: List[PreviewGap] = []
    cursor = 0
    for start, end in merged:
        if start > cursor:
            gaps.append(
                PreviewGap(
                    start_ms=cursor,
                    end_ms=start,
                    start_frame=frame_from_ms(cursor, rate),
                    end_frame=frame_from_ms(start, rate),
                )
            )
        cursor = max(cursor, end)
    return tuple(gaps)


def timeline_gaps(
    state: Any,
    fps: float,
    track_types: Optional[Mapping[int, str]] = None,
) -> Tuple[PreviewGap, ...]:
    """Return video gaps on the timeline, using the current mute policy."""
    rate = _fps(fps)
    clips, _warnings = normalize_preview_clips(state, rate, track_types)
    return _gaps_from_clips(clips, rate)


def _transition_mappings(
    state: Any,
    clips: Sequence[Dict[str, Any]],
    position: PreviewPosition,
    warnings: List[str],
) -> Tuple[TransitionMapping, ...]:
    by_id = {clip["id"]: clip for clip in clips}
    transitions: List[TransitionMapping] = []
    for data in _state_transitions(state):
        kind = _text(data.get("kind"))
        if kind not in _SUPPORTED_TRANSITIONS:
            continue
        from_id = _text(data.get("from_id"))
        to_id = _text(data.get("to_id"))
        first = by_id.get(from_id)
        second = by_id.get(to_id)
        if first is None or second is None:
            warnings.append(
                f"Skipped transition '{from_id}->{to_id}': clip unavailable"
            )
            continue
        track = _int(data.get("track_index", first["track_index"]))
        if first["track_index"] != track or second["track_index"] != track:
            warnings.append(
                f"Skipped transition '{from_id}->{to_id}': track mismatch"
            )
            continue

        first_end = first["start_ms"] + first["duration_ms"]
        second_end = second["start_ms"] + second["duration_ms"]
        overlap_start = max(first["start_ms"], second["start_ms"])
        overlap_end = min(first_end, second_end)
        if overlap_end <= overlap_start:
            continue
        overlap_length = overlap_end - overlap_start
        duration_ms = _int(data.get("duration_ms", overlap_length))
        if duration_ms > overlap_length:
            warnings.append(
                f"Transition '{from_id}->{to_id}': duration clamped to overlap"
            )
            duration_ms = overlap_length
        if duration_ms <= 0:
            continue
        window_end = overlap_start + duration_ms
        if position.ms < overlap_start or position.ms > window_end:
            continue
        progress = max(
            0.0,
            min(1.0, (position.ms - overlap_start) / float(duration_ms)),
        )
        transitions.append(
            TransitionMapping(
                from_id=from_id,
                to_id=to_id,
                track_index=track,
                kind=kind,
                duration_ms=duration_ms,
                progress=progress,
                from_active=first["start_ms"] <= position.ms < first_end,
                to_active=second["start_ms"] <= position.ms < second_end,
            )
        )
    return tuple(transitions)


def timeline_revision(
    state: Any,
    track_types: Optional[Mapping[int, str]] = None,
    defaults: Optional[Mapping[str, Any]] = None,
) -> str:
    """Return a stable hash of render-relevant timeline state.

    Hidden tracks are excluded from rendering (their clips are skipped by
    :func:`normalize_preview_clips`), so hidden-track state is render-relevant
    and included here. Effects, spatial offsets and track-type classification
    also affect rendering and are included.
    """
    clips = [
        {
            "id": _text(clip.get("id")),
            "path": _text(clip.get("path")),
            "start": _int(clip.get("start", clip.get("start_ms", 0))),
            "duration": _int(
                clip.get("duration", clip.get("duration_ms", 0))
            ),
            "in_point_ms": _int(clip.get("in_point_ms", 0)),
            "out_point_ms": _int(
                clip.get(
                    "out_point_ms",
                    clip.get("duration", clip.get("duration_ms", 0)),
                )
            ),
            "track_index": _int(clip.get("track_index", 0)),
            "speed": round(_number(clip.get("speed", 1.0), 1.0), 6),
            "smooth_slowmo": _as_bool_value(clip.get("smooth_slowmo", False)),
            "denoise_enabled": _as_bool_value(
                clip.get("denoise_enabled", False)
            ),
            "denoise_strength": round(
                max(
                    0.0,
                    min(
                        100.0,
                        _number(clip.get("denoise_strength", 50.0), 50.0),
                    ),
                ),
                6,
            ),
            "eq_bass_db": round(
                max(
                    -12.0,
                    min(12.0, _number(clip.get("eq_bass_db", 0.0), 0.0)),
                ),
                6,
            ),
            "eq_mid_db": round(
                max(
                    -12.0,
                    min(12.0, _number(clip.get("eq_mid_db", 0.0), 0.0)),
                ),
                6,
            ),
            "eq_treble_db": round(
                max(
                    -12.0,
                    min(12.0, _number(clip.get("eq_treble_db", 0.0), 0.0)),
                ),
                6,
            ),
            "duck_under_dialogue": _as_bool_value(
                clip.get("duck_under_dialogue", False)
            ),
            "duck_amount_db": round(
                max(
                    -24.0,
                    min(
                        0.0,
                        _number(clip.get("duck_amount_db", -12.0), -12.0),
                    ),
                ),
                6,
            ),
            "volume": round(_number(clip.get("volume", 1.0), 1.0), 6),
            "opacity": round(_number(clip.get("opacity", 1.0), 1.0), 6),
            "text_style": _json_safe(clip.get("text_style")),
            "text_overlay": _text(clip.get("text_overlay")),
            "grade": _json_safe(clip.get("grade")),
            "chroma": _json_safe(clip.get("chroma")),
            "pos_x": _int(clip.get("pos_x", 0)),
            "pos_y": _int(clip.get("pos_y", 0)),
            "scale": round(_number(clip.get("scale", 1.0), 1.0), 6),
            "rotation": round(_number(clip.get("rotation", 0.0), 0.0), 6),
            "fade_in_ms": _int(clip.get("fade_in_ms", 0)),
            "fade_out_ms": _int(clip.get("fade_out_ms", 0)),
            "keyframes": _json_safe(clip.get("keyframes")),
        }
        for clip in _state_clips(state)
    ]
    transitions = [
        {
            "kind": _text(item.get("kind")),
            "duration_ms": _int(item.get("duration_ms", 0)),
            "from_id": _text(item.get("from_id")),
            "to_id": _text(item.get("to_id")),
            "track_index": _int(item.get("track_index", 0)),
        }
        for item in _state_transitions(state)
    ]
    effective_types = {
        str(int(track)): _text(value, "video")
        for track, value in sorted((track_types or {}).items(), key=lambda item: int(item[0]))
    }
    effective_defaults = dict(defaults or {})
    payload = {
        "clips": sorted(clips, key=lambda item: item["id"]),
        "transitions": sorted(
            transitions,
            key=lambda item: (item["from_id"], item["to_id"], item["track_index"]),
        ),
        "subtitles": _json_safe(
            normalize_cues(getattr(state, "subtitles", []) or [])
        ),
        "muted_tracks": sorted(_track_set(getattr(state, "muted_tracks", ()))),
        "hidden_tracks": sorted(_track_set(getattr(state, "hidden_tracks", ()))),
        "solo_tracks": sorted(_track_set(getattr(state, "solo_tracks", ()))),
        "track_types": effective_types,
        "defaults": {
            "speed": round(
                _number(effective_defaults.get("speed", 1.0), 1.0), 6
            ),
            "smooth_slowmo": _as_bool_value(
                effective_defaults.get("smooth_slowmo", False)
            ),
            "denoise_enabled": _as_bool_value(
                effective_defaults.get("denoise_enabled", False)
            ),
            "denoise_strength": round(
                _number(effective_defaults.get("denoise_strength", 50.0), 50.0),
                6,
            ),
            "eq_bass_db": round(
                _number(effective_defaults.get("eq_bass_db", 0.0), 0.0), 6
            ),
            "eq_mid_db": round(
                _number(effective_defaults.get("eq_mid_db", 0.0), 0.0), 6
            ),
            "eq_treble_db": round(
                _number(effective_defaults.get("eq_treble_db", 0.0), 0.0), 6
            ),
            "duck_under_dialogue": _as_bool_value(
                effective_defaults.get("duck_under_dialogue", False)
            ),
            "duck_amount_db": round(
                _number(effective_defaults.get("duck_amount_db", -12.0), -12.0),
                6,
            ),
            "volume": round(
                _number(effective_defaults.get("volume", 1.0), 1.0), 6
            ),
            "text_style": _json_safe(effective_defaults.get("text_style")),
            "grade": _json_safe(effective_defaults.get("grade")),
            "chroma": _json_safe(effective_defaults.get("chroma")),
            "lut_path": _json_safe(effective_defaults.get("lut_path")),
        }
        if effective_defaults
        else None,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:20]


def _cache_key_from_revision(
    revision: str,
    position: PreviewPosition,
    mode: str,
) -> str:
    raw = (
        f"{revision}|{_text(mode, 'full').lower()}|"
        f"{position.frame}|{position.ms}|{position.fps:.6f}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def frame_cache_key(
    state: Any,
    frame: int,
    fps: float,
    mode: str = "full",
    track_types: Optional[Mapping[int, str]] = None,
    defaults: Optional[Mapping[str, Any]] = None,
) -> str:
    """Return a stable cache key for a timeline frame and preview mode."""
    position = position_from_frame(frame, fps)
    revision = timeline_revision(state, track_types, defaults)
    return _cache_key_from_revision(revision, position, mode)


def map_frame(
    state: Any,
    frame: int,
    fps: float,
    mode: str = "full",
    track_types: Optional[Mapping[int, str]] = None,
    defaults: Optional[Mapping[str, Any]] = None,
) -> PreviewFrame:
    """Map one timeline frame to active clips, source times and transitions."""
    rate = _fps(fps)
    position = position_from_frame(frame, rate)
    clips, warnings = normalize_preview_clips(
        state, rate, track_types, defaults
    )
    video = tuple(
        _clip_mapping(clip, position, warnings)
        for clip in _active_clips(clips, position, "video")
    )
    audio = tuple(
        _clip_mapping(clip, position, warnings)
        for clip in _active_clips(clips, position, "audio")
    )
    transitions = _transition_mappings(state, clips, position, warnings)
    gaps = _gaps_from_clips(clips, rate)
    current_gap = next(
        (
            gap
            for gap in gaps
            if gap.start_ms <= position.ms < gap.end_ms
        ),
        None,
    )
    revision = timeline_revision(state, track_types, defaults)
    return PreviewFrame(
        position=position,
        video_clips=video,
        audio_clips=audio,
        transitions=transitions,
        gap=current_gap,
        warnings=tuple(warnings),
        cache_key=_cache_key_from_revision(revision, position, mode),
        revision=revision,
        mode=_text(mode, "full").lower(),
    )


def map_ms(
    state: Any,
    position_ms: float,
    fps: float,
    mode: str = "full",
    track_types: Optional[Mapping[int, str]] = None,
    defaults: Optional[Mapping[str, Any]] = None,
) -> PreviewFrame:
    """Quantize a millisecond position and map that timeline frame."""
    rate = _fps(fps)
    return map_frame(
        state,
        position_from_ms(position_ms, rate).frame,
        rate,
        mode,
        track_types,
        defaults,
    )


__all__ = [
    "ClipMapping",
    "PreviewFrame",
    "PreviewGap",
    "PreviewPosition",
    "TransitionMapping",
    "frame_cache_key",
    "map_frame",
    "map_ms",
    "normalize_preview_clips",
    "position_from_frame",
    "position_from_ms",
    "timeline_gaps",
    "timeline_revision",
]
