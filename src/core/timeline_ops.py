"""Pure timeline geometry and edit helpers.

No Qt imports here: drag snapping, overlap resolution, trimming, rippling and
razor splits are all plain data operations so they can be unit-tested on a
headless machine without PySide6 or a display. Clips may be dicts (UI data)
or dataclass-like objects (core ``TimelineItem``).
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


def clamp(value: int, low: int, high: int) -> int:
    """Clamp *value* into ``[low, high]`` (tolerating a reversed range)."""
    if high < low:
        high = low
    return max(low, min(high, value))


def frame_duration_ms(fps: float) -> float:
    """Return the length of one frame in milliseconds."""
    try:
        rate = float(fps)
    except (TypeError, ValueError):
        rate = 30.0
    return 1000.0 / rate if rate > 0 else 1000.0 / 30.0


def frame_from_ms(position_ms: float, fps: float) -> int:
    """Convert a timeline position to the nearest frame index."""
    return max(0, int(round(float(position_ms) / frame_duration_ms(fps))))


def ms_from_frame(frame: int, fps: float) -> int:
    """Convert a frame index to a timeline position in milliseconds."""
    return max(0, int(round(int(frame) * frame_duration_ms(fps))))


def quantize_to_frame(position_ms: float, fps: float) -> int:
    """Snap a position to the frame grid (frame-accurate seeking)."""
    return ms_from_frame(frame_from_ms(position_ms, fps), fps)


def snap_to_frame(position_ms: float, fps: float, threshold_ms: int = 0) -> int:
    """Snap to frames when within *threshold_ms*, else keep the rounded ms."""
    position = max(0, int(round(float(position_ms))))
    frame_ms = quantize_to_frame(position, fps)
    if threshold_ms > 0 and abs(frame_ms - position) > threshold_ms:
        return position
    return frame_ms


def zoom_around(
    center_ms: float, scale: float, factor: float, minimum: float, maximum: float
) -> tuple[float, int]:
    """Return ``(new_scale, left_ms)`` keeping *center_ms* under the cursor."""
    current = max(minimum, min(maximum, float(scale)))
    target = max(minimum, min(maximum, current * float(factor)))
    if current <= 0 or target == current:
        return target, max(0, int(center_ms))
    left = float(center_ms) - float(center_ms) * current / target
    return target, max(0, int(round(left)))


def visible_time_range(
    left_ms: float, viewport_width_px: float, scale: float, margin_px: float = 0.0
) -> tuple[int, int]:
    """Return the inclusive time window currently visible in a viewport."""
    if scale <= 0 or viewport_width_px <= 0:
        return max(0, int(left_ms)), max(0, int(left_ms))
    margin_ms = max(0.0, float(margin_px)) / scale
    start = max(0, int(float(left_ms) - margin_ms))
    end = int(float(left_ms) + viewport_width_px / scale + margin_ms)
    return start, max(start, end)


def _value(clip: Any, *keys: str, default: Any = None) -> Any:
    """Read the first available key from a dict or dataclass-like clip."""
    if isinstance(clip, dict):
        for key in keys:
            if key in clip:
                return clip[key]
    else:
        for key in keys:
            if hasattr(clip, key):
                return getattr(clip, key)
    return default


def _start(clip: Any) -> int:
    return int(_value(clip, "start", "start_ms", default=0))


def _duration(clip: Any) -> int:
    return int(_value(clip, "duration", "duration_ms", default=0))


def ms_from_x(x: float, ms_to_px: float) -> int:
    """Convert a scene x-coordinate to milliseconds."""
    if ms_to_px <= 0:
        return 0
    return max(0, int(round(x / ms_to_px)))


def track_from_y(
    y: float, track_count: int, track_height: int = 80, top_offset: int = 5
) -> int:
    """Convert a scene y-coordinate to a clamped track index."""
    if track_count <= 0:
        return 0
    index = int(round((y - top_offset) / track_height))
    return clamp(index, 0, track_count - 1)


def clip_scene_y(track_index: int, track_height: int, top_offset: int) -> float:
    """Return the scene y of a clip's top edge on *track_index*.

    *top_offset* is the ruler band height plus the in-lane gap, so clips
    are placed below the ruler band instead of overlapping it.
    """
    return track_index * track_height + top_offset


def resolve_press_action(y: float, clip_hit: bool, ruler_height: float) -> str:
    """Decide what a timeline mouse press means: ``"clip"`` or ``"seek"``.

    A clip under the cursor always wins outside the ruler band so clips
    stay draggable; the ruler band itself and empty lanes scrub the playhead.
    """
    if clip_hit and y > ruler_height:
        return "clip"
    return "seek"


def scrub_position_ms(
    x: float,
    ms_to_px: float,
    snap_points: Iterable[int] = (),
    threshold_ms: int = 0,
    fps: float = 30.0,
    max_ms: Optional[int] = None,
) -> int:
    """Convert a scene x-coordinate to a frame-quantized playhead position.

    When *max_ms* (the timeline end) is given, the result is clamped to
    ``[0, max_ms]``: a mouse can be dragged arbitrarily far past the
    content while scrubbing, and that must stop at the end instead of
    sending the playhead to astronomical positions.
    """
    position = ms_from_x(x, ms_to_px)
    if threshold_ms > 0:
        position = snap_position(position, snap_points, threshold_ms)
    result = quantize_to_frame(position, fps)
    if max_ms is not None:
        result = clamp(result, 0, max(0, int(max_ms)))
    return result


def thumbnail_layout(w: float) -> tuple[int, int]:
    """Return ``(count, thumb_width)`` for a filmstrip across *w* pixels."""
    count = clamp(int(round(w / 80.0)), 3, 16)
    width = clamp(int(round(w / count)), 96, 240)
    return count, width


def thumbnail_source_rect(
    source_w: float, source_h: float, tile_w: float, tile_h: float
) -> tuple[float, float, float, float]:
    """Return the ``(x, y, w, h)`` source crop that fills a tile unstretched.

    The largest slice of the source frame matching the tile aspect is
    centre-cropped, so drawing never distorts the frame.
    """
    if source_w <= 0 or source_h <= 0 or tile_w <= 0 or tile_h <= 0:
        return (0.0, 0.0, max(0.0, source_w), max(0.0, source_h))
    source_aspect = source_w / source_h
    tile_aspect = tile_w / tile_h
    if source_aspect > tile_aspect:
        crop_w = source_h * tile_aspect
        return ((source_w - crop_w) / 2.0, 0.0, crop_w, source_h)
    crop_h = source_w / tile_aspect
    return (0.0, (source_h - crop_h) / 2.0, source_w, crop_h)


def snap_position(
    position_ms: int, targets: Iterable[int], threshold_ms: int
) -> int:
    """Snap *position_ms* to the nearest target within *threshold_ms*."""
    if threshold_ms <= 0:
        return position_ms
    closest: Optional[int] = None
    distance = threshold_ms + 1
    for target in targets:
        delta = abs(target - position_ms)
        if delta < distance:
            closest, distance = target, delta
    return closest if closest is not None and distance <= threshold_ms else position_ms


def clip_edges(clips: Iterable[Any], ignore_id: Optional[str] = None) -> List[int]:
    """Collect start/end times of clips, optionally skipping one clip."""
    edges: List[int] = []
    for clip in clips:
        if ignore_id is not None and _value(clip, "id", default=None) == ignore_id:
            continue
        start = _start(clip)
        edges.extend((start, start + _duration(clip)))
    return edges


def overlapping_clip(
    clips: Iterable[Any],
    start_ms: int,
    end_ms: int,
    ignore_id: Optional[str] = None,
    track_index: Optional[int] = None,
) -> Optional[str]:
    """Return the id of the first clip overlapping ``[start_ms, end_ms)``."""
    for clip in clips:
        if ignore_id is not None and _value(clip, "id", default=None) == ignore_id:
            continue
        if track_index is not None and _value(
            clip, "track_index", default=None
        ) != track_index:
            continue
        other_start = _start(clip)
        other_end = other_start + _duration(clip)
        if start_ms < other_end and other_start < end_ms:
            return _value(clip, "id", default=None)
    return None


def resolve_move(
    start_ms: int,
    duration_ms: int,
    target_track: int,
    clips: Sequence[Any],
    snap_points: Iterable[int],
    threshold_ms: int,
    ignore_id: Optional[str] = None,
) -> Optional[int]:
    """Return a snapped, overlap-free start for a move, or ``None`` if blocked."""
    snapped = snap_position(max(0, start_ms), snap_points, threshold_ms)
    if overlapping_clip(
        clips, snapped, snapped + duration_ms, ignore_id, target_track
    ) is not None:
        return None
    return snapped


def trim_bounds(
    start_ms: int,
    duration_ms: int,
    edge: str,
    delta_ms: int,
    min_duration_ms: int = 1,
) -> Tuple[int, int]:
    """Return ``(start, duration)`` after dragging *edge* by *delta_ms*."""
    end_ms = start_ms + duration_ms
    if edge == "start":
        new_start = clamp(start_ms + delta_ms, 0, end_ms - min_duration_ms)
        return new_start, end_ms - new_start
    if edge == "end":
        new_end = max(end_ms + delta_ms, start_ms + min_duration_ms)
        return start_ms, new_end - start_ms
    return start_ms, duration_ms


def resolve_trim(
    start_ms: int,
    duration_ms: int,
    edge: str,
    delta_ms: int,
    target_track: int,
    clips: Sequence[Any],
    snap_points: Iterable[int],
    threshold_ms: int,
    ignore_id: Optional[str] = None,
    min_duration_ms: int = 1,
) -> Optional[Tuple[int, int]]:
    """Return snapped, overlap-free ``(start, duration)`` or ``None``."""
    new_start, new_duration = trim_bounds(
        start_ms, duration_ms, edge, delta_ms, min_duration_ms
    )
    if edge == "start":
        new_start = snap_position(new_start, snap_points, threshold_ms)
        new_start = clamp(new_start, 0, start_ms + duration_ms - min_duration_ms)
        new_duration = start_ms + duration_ms - new_start
    else:
        snapped_end = snap_position(
            new_start + new_duration, snap_points, threshold_ms
        )
        new_duration = max(snapped_end - new_start, min_duration_ms)

    if overlapping_clip(
        clips,
        new_start,
        new_start + new_duration,
        ignore_id,
        target_track,
    ) is not None:
        return None
    return new_start, new_duration


def ripple_shift(
    clips: Iterable[Any],
    from_ms: int,
    delta_ms: int,
    ignore_ids: Sequence[str] = (),
) -> List[Tuple[str, int]]:
    """Return ``(id, new_start)`` updates for clips beginning at/after a point."""
    if delta_ms == 0:
        return []
    updates: List[Tuple[str, int]] = []
    for clip in clips:
        clip_id = _value(clip, "id", default=None)
        if clip_id is None or clip_id in ignore_ids:
            continue
        if _start(clip) >= from_ms:
            updates.append((clip_id, max(0, _start(clip) + delta_ms)))
    return updates


def razor_segments(
    start_ms: int,
    duration_ms: int,
    split_ms: int,
    in_point_ms: int = 0,
    out_point_ms: int = 0,
) -> List[Tuple[int, int, int, int]]:
    """Split a clip into ``(start, duration, in, out)`` segments."""
    end_ms = start_ms + duration_ms
    if not start_ms < split_ms < end_ms:
        return []
    first = split_ms - start_ms
    return [
        (start_ms, first, in_point_ms, in_point_ms + first),
        (split_ms, end_ms - split_ms, in_point_ms + first, out_point_ms),
    ]


def _with_start(clip: Any, start_ms: int) -> Any:
    """Return a copy of *clip* with its start moved to *start_ms*."""
    if isinstance(clip, dict):
        updated = dict(clip)
        updated["start"] = start_ms
        if "start_ms" in updated:
            updated["start_ms"] = start_ms
        return updated
    return replace(clip, start_ms=start_ms)


def ripple_delete_plan(
    clips: Sequence[Any],
    item_id: str,
    locked_ids: Sequence[str] = (),
) -> Tuple[Optional[Any], List[Tuple[str, int]]]:
    """Plan a ripple delete: remove *item_id*, pull later same-track clips left."""
    target = next(
        (clip for clip in clips if _value(clip, "id", default=None) == item_id),
        None,
    )
    if target is None or item_id in locked_ids:
        return None, []
    duration = _duration(target)
    if duration <= 0:
        return target, []
    track = _value(target, "track_index", default=0)
    peers = [
        clip
        for clip in clips
        if _value(clip, "id", default=None) != item_id
        and _value(clip, "id", default=None) not in locked_ids
        and _value(clip, "track_index", default=0) == track
    ]
    shifts = ripple_shift(
        peers,
        _start(target) + duration,
        -duration,
        (item_id,),
    )
    return target, shifts


def apply_ripple_plan(
    clips: Sequence[Any], item_id: str, shifts: Sequence[Tuple[str, int]]
) -> List[Any]:
    """Apply a ripple-delete plan to a clip collection without mutating inputs."""
    updates = dict(shifts)
    result: List[Any] = []
    for clip in clips:
        clip_id = _value(clip, "id", default=None)
        if clip_id == item_id:
            continue
        result.append(_with_start(clip, updates[clip_id]) if clip_id in updates else clip)
    return result


def _updated(clip: Any, **changes: Any) -> Any:
    """Return a copy of *clip* with selected fields replaced."""
    if isinstance(clip, dict):
        updated = dict(clip)
        updated.update(changes)
        return updated
    return replace(clip, **changes)


def _source_delta(clip: Any, timeline_delta_ms: int) -> int:
    speed = _number(_value(clip, "speed", default=1.0), 1.0)
    if speed <= 0:
        speed = 1.0
    return int(round(timeline_delta_ms * speed))


def _number(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _frame_delta(delta_ms: int, fps: float) -> int:
    frame = frame_duration_ms(fps)
    return int(round(float(delta_ms) / frame)) * int(round(frame))


def trim_clip(
    clip: Any, edge: str, delta_ms: int, fps: float, min_frames: int = 1
) -> Any:
    """Trim *clip* while keeping its source in/out points frame-accurate."""
    start = _start(clip)
    duration = _duration(clip)
    frame = max(1, int(round(frame_duration_ms(fps))))
    minimum = max(1, int(min_frames)) * frame
    new_start, new_duration = trim_bounds(
        start, duration, edge, _frame_delta(delta_ms, fps), minimum
    )
    new_start = quantize_to_frame(new_start, fps)
    end = quantize_to_frame(new_start + new_duration, fps)
    new_duration = max(frame, end - new_start)
    applied = (
        new_start - start if edge == "start" else new_duration - duration
    )
    in_ms = int(_value(clip, "in_point_ms", "in", default=0))
    out_ms = int(
        _value(clip, "out_point_ms", "out", default=in_ms + duration)
    )
    source_shift = _source_delta(clip, applied)
    if edge == "start":
        in_ms = max(0, in_ms + source_shift)
        out_ms = max(in_ms + 1, out_ms)
    else:
        out_ms = max(in_ms + 1, out_ms + source_shift)
    # Never extend the visible source window past the media length.
    source_limit = int(_number(_value(clip, "source_duration_ms", default=0), 0))
    if source_limit > 0:
        if edge == "start":
            in_ms = min(in_ms, source_limit - 1)
        out_ms = min(max(in_ms + 1, out_ms), source_limit)
        speed = _number(_value(clip, "speed", default=1.0), 1.0)
        if speed <= 0:
            speed = 1.0
        max_duration = max(1, int((out_ms - in_ms) / speed))
        if new_duration > max_duration:
            if edge == "start":
                new_start = start + duration - max_duration
            new_duration = max_duration
    return _updated(
        clip,
        start=new_start,
        duration=new_duration,
        in_point_ms=in_ms,
        out_point_ms=out_ms,
    )


def roll_edit(
    first: Any,
    second: Any,
    delta_ms: int,
    fps: float,
    min_frames: int = 1,
) -> Optional[Tuple[Any, Any]]:
    """Move the boundary between two adjacent clips without changing their sum."""
    frame = max(1, int(round(frame_duration_ms(fps))))
    delta = _frame_delta(delta_ms, fps)
    first_duration = _duration(first)
    second_duration = _duration(second)
    minimum = max(1, int(min_frames)) * frame
    delta = clamp(delta, minimum - first_duration, second_duration - minimum)
    if delta == 0:
        return first, second
    first_in = int(_value(first, "in_point_ms", "in", default=0))
    first_out = int(
        _value(first, "out_point_ms", "out", default=first_in + first_duration)
    )
    second_in = int(_value(second, "in_point_ms", "in", default=0))
    second_out = int(
        _value(second, "out_point_ms", "out", default=second_in + second_duration)
    )
    updated_first = _updated(
        first,
        duration=first_duration + delta,
        in_point_ms=first_in,
        out_point_ms=first_out + _source_delta(first, delta),
    )
    updated_second = _updated(
        second,
        start=_start(second) + delta,
        duration=second_duration - delta,
        in_point_ms=second_in + _source_delta(second, delta),
        out_point_ms=second_out,
    )
    return updated_first, updated_second


def slip_edit(clip: Any, delta_ms: int, fps: float) -> Any:
    """Shift source in/out points while keeping the timeline position fixed."""
    in_ms = int(_value(clip, "in_point_ms", "in", default=0))
    out_ms = int(
        _value(clip, "out_point_ms", "out", default=in_ms + _duration(clip))
    )
    span = out_ms - in_ms
    new_in = max(0, in_ms + _source_delta(clip, _frame_delta(delta_ms, fps)))
    return _updated(clip, in_point_ms=new_in, out_point_ms=new_in + span)


def slide_edit(
    clip: Any,
    peers: Sequence[Any],
    delta_ms: int,
    fps: float,
) -> Tuple[Any, List[Tuple[str, int]]]:
    """Move *clip* and shift same-track neighbours to keep them adjacent."""
    delta = _frame_delta(delta_ms, fps)
    if delta == 0:
        return clip, []
    start = _start(clip)
    duration = _duration(clip)
    new_start = max(0, start + delta)
    applied = new_start - start
    clip_id = _value(clip, "id", default=None)
    track = _value(clip, "track_index", default=0)
    updates: List[Tuple[str, int]] = []
    if applied:
        for peer in peers:
            peer_id = _value(peer, "id", default=None)
            if peer_id is None or peer_id == clip_id:
                continue
            if _value(peer, "track_index", default=0) != track:
                continue
            peer_start = _start(peer)
            peer_end = peer_start + _duration(peer)
            if applied > 0 and peer_start >= start + duration:
                updates.append((peer_id, peer_start + applied))
            elif applied < 0 and peer_end <= start:
                updates.append((peer_id, peer_start + applied))
    return _with_start(clip, new_start), updates


def duplicate_clips(clips: Sequence[Any], ids: Sequence[str]) -> List[Any]:
    """Copy selected clips, preserving all metadata, with fresh ids."""
    selected = {str(item_id) for item_id in ids}
    existing = {str(_value(clip, "id", default="")) for clip in clips}
    copies: List[Any] = []
    for clip in clips:
        clip_id = str(_value(clip, "id", default=""))
        if clip_id not in selected:
            continue
        duration = _duration(clip)
        base = f"{clip_id}_copy"
        new_id = base
        counter = 1
        while new_id in existing:
            new_id = f"{base}_{counter}"
            counter += 1
        existing.add(new_id)
        copies.append(_updated(clip, id=new_id, start=_start(clip) + duration))
    return copies


def move_clips(
    clips: Sequence[Any],
    ids: Sequence[str],
    delta_ms: int,
    fps: float,
    target_track_delta: int = 0,
    snap_points: Iterable[int] = (),
    threshold_ms: int = 0,
) -> Optional[List[Tuple[str, int, int]]]:
    """Plan a collision-free multi-selection move preserving relative offsets."""
    selected = {str(item_id) for item_id in ids}
    chosen = [
        clip for clip in clips if str(_value(clip, "id", default="")) in selected
    ]
    if not chosen:
        return None
    shift = snap_position(_frame_delta(delta_ms, fps), snap_points, threshold_ms)
    others = [clip for clip in clips if clip not in chosen]
    result: List[Tuple[str, int, int]] = []
    for clip in chosen:
        new_start = max(0, _start(clip) + shift)
        new_track = _value(clip, "track_index", default=0) + target_track_delta
        if new_track < 0 or overlapping_clip(
            others, new_start, new_start + _duration(clip), track_index=new_track
        ):
            return None
        result.append(
            (str(_value(clip, "id", default="")), new_start, new_track)
        )
    return result
