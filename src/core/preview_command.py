"""Qt-free FFmpeg command generation for timeline frame preview.

The command produced here streams raw RGB24 frames from one active video clip
to stdout. It is intentionally independent of Qt so it can be tested with
real FFmpeg on a headless machine.
"""

from __future__ import annotations

import math
import re
import subprocess
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any, Dict, List, Mapping, Optional, Tuple

from src.core.chroma import build_chroma_filter
from src.core.keyframes import keyframe_entries, keyframe_expression
from src.core.subtitles import normalize_cues
from src.core.ffmpeg_runner import no_window_creationflags
from src.core.grading import build_grade_filter, build_lut_filter, normalize_grade
from src.core.text_styles import TextStyle, build_drawtext, strip_fontweight, style_from_dict
from src.core.transitions import (
    safe_xfade_duration_ms,
    transition_fade_map,
    video_transition_fade_map,
    xfade_type_for,
)
from src.core.preview_timeline import (
    ClipMapping,
    normalize_preview_clips,
    position_from_frame,
)

_MODE_SCALE = {
    "full": 1,
    "1/1": 1,
    "half": 2,
    "1/2": 2,
    "quarter": 4,
    "1/4": 4,
}


@lru_cache(maxsize=8)
def _ffmpeg_supports_fps_mode(ffmpeg_bin: str) -> bool:
    """Return whether this FFmpeg build accepts ``-fps_mode``.

    FFmpeg 8 removed the legacy ``-vsync`` option, so preview commands must
    use ``-fps_mode passthrough`` on newer builds and ``-vsync 0`` on older
    ones.
    """
    try:
        result = subprocess.run(
            [str(ffmpeg_bin), "-hide_banner", "-h", "full"],
            capture_output=True,
            timeout=10,
            creationflags=no_window_creationflags(),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    output = (result.stdout or b"").decode("utf-8", "replace")
    return "-fps_mode" in output


def _fps_mode_args(ffmpeg_bin: str) -> List[str]:
    """Return the frame-pacing option supported by this FFmpeg build."""
    if _ffmpeg_supports_fps_mode(ffmpeg_bin):
        return ["-fps_mode", "passthrough"]
    return ["-vsync", "0"]


def normalize_mode(mode: str) -> str:
    """Return a canonical preview mode name."""
    key = str(mode or "full").strip().lower()
    return "full" if key not in _MODE_SCALE else (
        "full" if _MODE_SCALE[key] == 1 else (
            "half" if _MODE_SCALE[key] == 2 else "quarter"
        )
    )


def preview_dimensions(resolution: str, mode: str = "full") -> Tuple[int, int]:
    """Return even preview dimensions for a project resolution and mode."""
    parts = str(resolution).lower().split("x")
    if len(parts) != 2:
        raise ValueError(f"Invalid resolution '{resolution}'")
    width, height = int(parts[0]), int(parts[1])
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid resolution '{resolution}'")
    divisor = _MODE_SCALE.get(str(mode or "full").strip().lower(), 1)
    preview_w = max(2, (width // divisor // 2) * 2)
    preview_h = max(2, (height // divisor // 2) * 2)
    return preview_w, preview_h


def auto_preview_mode(resolution: str) -> str:
    """Default scaled preview mode for a resolution (export stays native).

    >=4K previews at quarter, >=1080p at half, smaller stays full so
    raw 4K60 RGB24 frames never hit the GUI pipe by default.
    """
    try:
        parts = str(resolution).lower().split("x")
        if len(parts) != 2:
            return "full"
        width, height = int(parts[0]), int(parts[1])
    except (TypeError, ValueError):
        return "full"
    if width <= 0 or height <= 0:
        return "full"
    if width >= 3840 or width * height >= 3840 * 2160:
        return "quarter"
    if width * height >= 1920 * 1080:
        return "half"
    return "full"


@dataclass(frozen=True)
class PreviewCommand:
    """A runnable FFmpeg command plus the expected raw-frame geometry."""

    argv: Tuple[str, ...]
    width: int
    height: int
    fps: float
    frame_size: int
    clip_id: str
    source_ms: int
    duration_ms: int
    mode: str

    @property
    def frame_bytes(self) -> int:
        return self.frame_size


def black_frame_bytes(width: int, height: int, count: int = 1) -> bytes:
    """Return RGB24 black frames for timeline gaps."""
    if width <= 0 or height <= 0 or count <= 0:
        return b""
    return bytes(width * height * 3 * count)


def build_preview_command(
    mapping: ClipMapping,
    fps: float,
    resolution: str,
    mode: str = "full",
    ffmpeg_bin: str = "ffmpeg",
    frame_limit: Optional[int] = None,
) -> PreviewCommand:
    """Build one long-lived rawvideo decode command for an active clip."""
    canonical_mode = normalize_mode(mode)
    width, height = preview_dimensions(resolution, canonical_mode)
    rate = float(fps) if fps and float(fps) > 0 else 30.0

    source_sec = max(0, mapping.source_ms) / 1000.0
    remaining_source_ms = max(0, mapping.out_point_ms - mapping.source_ms)
    speed = mapping.speed if mapping.speed > 0 else 1.0
    remaining_timeline_ms = int(round(remaining_source_ms / speed))

    filters = [
        f"setpts=(PTS-STARTPTS)/{speed:.6f}",
        f"fps={rate:.6f}",
        f"scale={width}:{height}:force_original_aspect_ratio=decrease",
    ]
    filters.extend(
        _transform_filters(
            width,
            height,
            getattr(mapping, "scale", 1.0),
            getattr(mapping, "pos_x", 0),
            getattr(mapping, "pos_y", 0),
            getattr(mapping, "rotation", 0.0),
        )
    )
    filters.append("format=rgb24")
    argv = [
        str(ffmpeg_bin),
        "-y",
        "-nostdin",
        "-v",
        "error",
        "-ss",
        f"{source_sec:.3f}",
        "-i",
        str(mapping.path),
        "-vf",
        ",".join(filters),
        "-an",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        *_fps_mode_args(ffmpeg_bin),
    ]
    if remaining_timeline_ms > 0:
        argv.extend(["-t", f"{remaining_timeline_ms / 1000.0:.3f}"])
    if frame_limit is not None and frame_limit > 0:
        argv.extend(["-frames:v", str(frame_limit)])
    argv.append("pipe:1")

    return PreviewCommand(
        argv=tuple(argv),
        width=width,
        height=height,
        fps=rate,
        frame_size=width * height * 3,
        clip_id=mapping.id,
        source_ms=mapping.source_ms,
        duration_ms=remaining_timeline_ms,
        mode=canonical_mode,
    )


def _transition_fades(state: Any) -> Tuple[Dict[str, int], Dict[str, int]]:
    # Phase W2: preview video fades only cover blend-like kinds; spatial
    # kinds (wipe/slide/...) preview as a hard cut unless the two-clip
    # xfade pair path below renders them for real.
    fades = video_transition_fade_map(getattr(state, "transitions", ()) or ())
    fade_in: Dict[str, int] = {}
    fade_out: Dict[str, int] = {}
    for clip_id, (in_ms, out_ms) in fades.items():
        fade_in[clip_id] = in_ms
        fade_out[clip_id] = out_ms
    return fade_in, fade_out


def _drawtext_filter(value: Any, time_shift: float = 0.0) -> str:
    if not value:
        return ""
    style = style_from_dict(value) if isinstance(value, dict) else value
    if not isinstance(style, TextStyle) or not style.text:
        return ""
    if (
        time_shift
        and style.start_sec is not None
        and style.end_sec is not None
        and style.end_sec > style.start_sec
    ):
        start = max(0.0, style.start_sec + time_shift)
        end = style.end_sec + time_shift
        if end <= 0:
            return ""
        style = replace(style, start_sec=start, end_sec=end)
    return strip_fontweight(build_drawtext(style))


def _transform_filters(
    width: int,
    height: int,
    scale: Any,
    pos_x: Any,
    pos_y: Any,
    rotation_deg: Any,
) -> List[str]:
    """Scale/rotate/position stage after the aspect-fit scale.

    Mirrors ``sequence_renderer._transform_filters`` (preview/export
    parity): identity values reproduce the historical centred pad;
    otherwise percentage scale and/or rotation runs first, then a
    centre+offset crop/pad pair. ``pos_x``/``pos_y`` are pixel offsets
    from the centred placement.
    """
    try:
        scale = float(scale)
    except (TypeError, ValueError):
        scale = 1.0
    try:
        rotation_deg = float(rotation_deg)
    except (TypeError, ValueError):
        rotation_deg = 0.0
    try:
        px = int(pos_x or 0)
    except (TypeError, ValueError):
        px = 0
    try:
        py = int(pos_y or 0)
    except (TypeError, ValueError):
        py = 0
    if scale == 1.0 and not px and not py and not rotation_deg:
        return [f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"]
    out: List[str] = []
    if scale != 1.0:
        out.append(f"scale=iw*{scale:.6f}:ih*{scale:.6f}")
    if rotation_deg:
        rad = math.radians(rotation_deg)
        out.append(
            f"rotate={rad:.6f}:"
            f"ow=iw*abs(cos({rad:.6f}))+ih*abs(sin({rad:.6f})):"
            f"oh=iw*abs(sin({rad:.6f}))+ih*abs(cos({rad:.6f})):"
            f"fillcolor=black"
        )
    out.append(
        f"crop=min(iw\\,{width}):min(ih\\,{height}):"
        f"min(max(0\\,(iw-{width})/2{px:+d})\\,max(0\\,iw-{width})):"
        f"min(max(0\\,(ih-{height})/2{py:+d})\\,max(0\\,ih-{height}))"
    )
    out.append(
        f"pad={width}:{height}:"
        f"min(max(0\\,(ow-iw)/2{px:+d})\\,max(0\\,ow-iw)):"
        f"min(max(0\\,(oh-ih)/2{py:+d})\\,max(0\\,oh-ih))"
    )
    return out


def _animated_transform_filters_preview(clip, width, height, fps, base_ms, pre_roll_ms):
    keyframes = clip.get("keyframes")
    scale_entries = keyframe_entries(keyframes, "scale")
    posx_entries = keyframe_entries(keyframes, "pos_x")
    posy_entries = keyframe_entries(keyframes, "pos_y")
    if not scale_entries and not posx_entries and not posy_entries:
        return _transform_filters(
            width,
            height,
            clip.get("scale", 1.0),
            clip.get("pos_x", 0),
            clip.get("pos_y", 0),
            clip.get("rotation", 0.0),
        )
    try:
        static_scale = float(clip.get("scale", 1.0))
    except (TypeError, ValueError):
        static_scale = 1.0
    try:
        rotation_deg = float(clip.get("rotation", 0.0) or 0.0)
    except (TypeError, ValueError):
        rotation_deg = 0.0
    try:
        static_px = int(clip.get("pos_x", 0) or 0)
    except (TypeError, ValueError):
        static_px = 0
    try:
        static_py = int(clip.get("pos_y", 0) or 0)
    except (TypeError, ValueError):
        static_py = 0
    t_offset = (base_ms - pre_roll_ms - int(clip.get("start_ms", 0) or 0)) / 1000.0
    # F2 v2 mirror of sequence_renderer._animated_transform_filters:
    # canvas crop/pad first, then supersampled zoompan with z=value
    # and literal s=WxH. zoompan clamps zoom<1 to the full frame, so
    # animated scale below 1.0 renders as 1.0 in preview too.
    out = []
    if not scale_entries and static_scale != 1.0:
        out.append(f"scale=iw*{static_scale:.6f}:ih*{static_scale:.6f}")
    if rotation_deg:
        rad = math.radians(rotation_deg)
        out.append(
            f"rotate={rad:.6f}:"
            f"ow=iw*abs(cos({rad:.6f}))+ih*abs(sin({rad:.6f})):"
            f"oh=iw*abs(sin({rad:.6f}))+ih*abs(cos({rad:.6f})):"
            f"fillcolor=black"
        )
    _px = 0 if (posx_entries or posy_entries) else static_px
    _py = 0 if (posx_entries or posy_entries) else static_py
    out.append(
        f"crop=min(iw\\,{width}):min(ih\\,{height}):"
        f"min(max(0\\,(iw-{width})/2{_px:+d})\\,max(0\\,iw-{width})):"
        f"min(max(0\\,(ih-{height})/2{_py:+d})\\,max(0\\,ih-{height}))"
    )
    out.append(
        f"pad={width}:{height}:"
        f"min(max(0\\,(ow-iw)/2{_px:+d})\\,max(0\\,ow-iw)):"
        f"min(max(0\\,(oh-ih)/2{_py:+d})\\,max(0\\,oh-ih))"
    )
    if scale_entries:
        rate_value = float(fps) if fps and float(fps) > 0 else 30.0
        expr = keyframe_expression(
            scale_entries, var="in", offset=t_offset, rate=1.0 / rate_value, escape_commas=True
        )
        out.append("scale=iw*4:ih*4")
        out.append(
            "zoompan=z='max(1\\,(" + expr + "))':"
            "x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d=1:"
            f"s={width * 4}x{height * 4}"
        )
        out.append("scale=iw/4:ih/4")
    if posx_entries or posy_entries:
        expr_x = (
            keyframe_expression(posx_entries, var="t", offset=t_offset, escape_commas=True)
            if posx_entries
            else f"{static_px:.6f}"
        )
        expr_y = (
            keyframe_expression(posy_entries, var="t", offset=t_offset, escape_commas=True)
            if posy_entries
            else f"{static_py:.6f}"
        )
        mx = (
            int(math.ceil(max(abs(float(e.value)) for e in posx_entries)))
            if posx_entries
            else abs(static_px)
        )
        my = (
            int(math.ceil(max(abs(float(e.value)) for e in posy_entries)))
            if posy_entries
            else abs(static_py)
        )
        w2 = width + 2 * mx
        h2 = height + 2 * my
        out.append(
            f"crop=min(iw\\,{w2}):min(ih\\,{h2}):"
            f"'max(0\\,(iw-{w2})/2)':'max(0\\,(ih-{h2})/2)'"
        )
        out.append(f"pad={w2}:{h2}:(ow-iw)/2:(oh-ih)/2")
        out.append(
            f"crop={width}:{height}:"
            f"'min(max(0\\,{mx}-({expr_x}))\\,{2 * mx})':"
            f"'min(max(0\\,{my}-({expr_y}))\\,{2 * my})'"
        )
    # No pos keyframes: canvas crop/pad above applied static pos.
    return out


def _subtitle_drawtexts(cues, base_ms):
    out = []
    for cue in normalize_cues(cues):
        style = cue.get("style") or {}
        rendered = _drawtext_filter(
            {
                "text": str(cue.get("text", "")).replace("\n", " "),
                "position": str(style.get("position", "bottom")),
                "size": int(style.get("font_size", 48) or 48),
                "color": str(style.get("color", "white")),
                "start_sec": float(cue.get("start_ms", 0) or 0) / 1000.0,
                "end_sec": float(cue.get("end_ms", 0) or 0) / 1000.0,
            },
            -base_ms / 1000.0,
        )
        if rendered:
            out.append(rendered)
    return out


def _composed_clip_filters(
    clip: Dict[str, Any],
    width: int,
    height: int,
    fps: float,
    base_ms: int,
    pre_roll_ms: int,
    fade_in_ms: int,
    fade_out_ms: int,
    for_xfade: bool = False,
) -> List[str]:
    speed = clip["speed"] if clip["speed"] > 0 else 1.0
    clip_start_rel = clip["start_ms"] - base_ms
    offset_ms = max(0, clip_start_rel)
    filters = [
        f"setpts=(PTS-STARTPTS)/{speed:.6f}+{offset_ms / 1000.0:.3f}/TB",
        f"fps={fps:.6f}",
        "settb=AVTB",
    ]
    chroma = build_chroma_filter(clip.get("chroma"))
    if chroma:
        filters.append(chroma)
    grade = build_grade_filter(normalize_grade(clip.get("grade")))
    if grade:
        filters.append(grade)
    lut = build_lut_filter(clip.get("lut_path"))
    if lut:
        filters.append(lut)
    filters.append(
        f"scale={width}:{height}:force_original_aspect_ratio=decrease"
    )
    filters.extend(
        _animated_transform_filters_preview(
            clip, width, height, fps, base_ms, pre_roll_ms
        )
    )
    drawtext = _drawtext_filter(
        clip.get("text_style") or clip.get("text_overlay"),
        -base_ms / 1000.0,
    )
    if drawtext:
        filters.append(drawtext)
    opacity_entries = keyframe_entries(clip.get("keyframes"), "opacity")
    if opacity_entries:
        _t_off = (base_ms - pre_roll_ms - int(clip.get("start_ms", 0) or 0)) / 1000.0
        _expr = keyframe_expression(
            opacity_entries, var="T", offset=_t_off, escape_commas=True
        )
        if for_xfade:
            filters.append(
                f"format=gbrp,geq=r='r(X\\,Y)*({_expr})':"
                f"g='g(X\\,Y)*({_expr})':b='b(X\\,Y)*({_expr})'"
            )
        else:
            filters.append(
                f"format=rgba,geq=r='r(X\\,Y)':g='g(X\\,Y)':b='b(X\\,Y)':"
                f"a='alpha(X\\,Y)*({_expr})',format=rgba"
            )
    elif for_xfade:
        if clip["opacity"] < 1.0:
            # ``xfade`` has no alpha channel, so dim the RGB planes instead;
            # an RGBA alpha channel would be dropped by the pixel format.
            filters.append(
                f"format=gbrp,colorchannelmixer=rr={clip['opacity']:.3f}:"
                f"gg={clip['opacity']:.3f}:bb={clip['opacity']:.3f}"
            )
    if for_xfade:
        filters.append("format=yuv420p")
    elif not opacity_entries:
        filters.append("format=yuva420p")
        if clip["opacity"] < 1.0:
            filters.append(f"colorchannelmixer=aa={clip['opacity']:.3f}")
    if fade_in_ms > 0:
        start = max(
            0, clip_start_rel + pre_roll_ms
        ) / 1000.0
        filters.append(
            f"fade=t=in:st={start:.3f}:d={fade_in_ms / 1000.0:.3f}:alpha=1"
        )
    if fade_out_ms > 0:
        local_end = max(
            0,
            clip_start_rel
            + clip["duration_ms"]
            - fade_out_ms
            + pre_roll_ms,
        )
        filters.append(
            f"fade=t=out:st={local_end / 1000.0:.3f}:"
            f"d={fade_out_ms / 1000.0:.3f}:alpha=1"
        )
    if pre_roll_ms > 0:
        filters.append(
            f"trim=start={pre_roll_ms / 1000.0:.3f},setpts=PTS-STARTPTS"
        )
    return filters


def build_composed_preview_command(
    state: Any,
    frame: int,
    fps: float,
    resolution: str,
    mode: str = "full",
    ffmpeg_bin: str = "ffmpeg",
    track_types: Optional[Mapping[int, str]] = None,
    frame_limit: Optional[int] = None,
    defaults: Optional[Mapping[str, Any]] = None,
    continuous: bool = False,
) -> PreviewCommand:
    """Build a multi-track rawvideo command from real timeline state.

    ``continuous`` removes the ten-second output window and frame cap so one
    process can stream the rest of the sequence without a worker rollover.
    """
    canonical_mode = normalize_mode(mode)
    width, height = preview_dimensions(resolution, canonical_mode)
    rate = float(fps) if fps and float(fps) > 0 else 30.0
    position = position_from_frame(frame, rate)
    base_ms = position.ms

    clips, _warnings = normalize_preview_clips(
        state, rate, track_types, defaults
    )
    video = [
        clip
        for clip in clips
        if clip["track_type"] != "audio"
        and clip["start_ms"] + clip["duration_ms"] > base_ms
    ]
    if continuous:
        sequence_end = max(
            [clip["start_ms"] + clip["duration_ms"] for clip in clips]
            or [base_ms]
        )
        window_ms = max(500, sequence_end - base_ms)
    else:
        sequence_end = max(
            [clip["start_ms"] + clip["duration_ms"] for clip in video]
            or [base_ms]
        )
        window_ms = max(500, min(10000, sequence_end - base_ms + 500))
    window_sec = window_ms / 1000.0

    cue_filters = _subtitle_drawtexts(
        getattr(state, "subtitles", []) or [], base_ms
    )
    cue_chain = (",".join(cue_filters) + ",") if cue_filters else ""
    fade_in, fade_out = _transition_fades(state)
    video_ids = {clip["id"] for clip in video}
    source_to_target: Dict[str, str] = {}
    for item in getattr(state, "transitions", ()) or ():
        if xfade_type_for(item.get("kind", "crossfade")) is not None:
            source = str(item.get("from_id", ""))
            target = str(item.get("to_id", ""))
            if source and target:
                source_to_target[source] = target
    clip_fades: Dict[str, Tuple[int, int, int]] = {}
    for clip in video:
        clip_id = clip["id"]
        # Video fades honor BOTH transition crossfades and the clip-level
        # Fade In/Fade Out (Effect Controls), clamped to half the clip.
        fi = min(
            max(
                int(fade_in.get(clip_id, 0)),
                int(clip.get("fade_in_ms", 0) or 0),
            ),
            clip["duration_ms"] // 2,
        )
        fo = min(
            max(
                int(fade_out.get(clip_id, 0)),
                int(clip.get("fade_out_ms", 0) or 0),
            ),
            clip["duration_ms"] // 2,
        )
        if fo and source_to_target.get(clip_id) in video_ids:
            fo = 0
        clip_start_rel = clip["start_ms"] - base_ms
        if fi and clip_start_rel + fi <= 0:
            fi = 0
        pre_roll = 0
        if fi and clip_start_rel < 0:
            pre_roll = max(pre_roll, -clip_start_rel)
        fade_out_start = clip_start_rel + clip["duration_ms"] - fo
        if fo and fade_out_start < 0:
            pre_roll = max(pre_roll, -fade_out_start)
        elapsed = max(0, base_ms - clip["start_ms"])
        clip_fades[clip_id] = (fi, fo, min(pre_roll, elapsed))

    output = [
        str(ffmpeg_bin), "-y", "-nostdin", "-v", "error",
    ]
    if not video:
        source = f"color=c=black:s={width}x{height}:r={rate:.6f}:d={window_sec:.3f}"
        if cue_filters:
            output += [
                "-f", "lavfi", "-i", source,
                "-filter_complex", "0:v," + ",".join(cue_filters) + "[vout]",
                "-map", "[vout]",
                "-f", "rawvideo", "-pix_fmt", "rgb24",
                *_fps_mode_args(ffmpeg_bin),
            ]
        else:
            output += [
                "-f", "lavfi", "-i", source,
                "-f", "rawvideo", "-pix_fmt", "rgb24",
                *_fps_mode_args(ffmpeg_bin),
            ]
    else:
        for clip in video:
            elapsed = max(0, base_ms - clip["start_ms"])
            pre_roll = clip_fades[clip["id"]][2]
            source_ms = clip["in_point_ms"] + int(round(elapsed * clip["speed"]))
            if pre_roll:
                source_ms -= int(round(pre_roll * clip["speed"]))
            source_ms = min(
                max(clip["in_point_ms"], source_ms),
                max(clip["in_point_ms"], clip["out_point_ms"] - 1),
            )
            source_duration = max(
                0.001, (clip["out_point_ms"] - source_ms) / 1000.0
            )
            output.extend(
                [
                    "-ss", f"{source_ms / 1000.0:.3f}",
                    "-t", f"{source_duration:.3f}",
                    "-i", str(clip["path"]),
                ]
            )

        pair_transition = None
        if (
            len(video) == 2
            and video[0]["track_index"] == video[1]["track_index"]
        ):
            first, second = video
            for item in getattr(state, "transitions", ()) or ():
                xfade_kind = xfade_type_for(item.get("kind", "crossfade"))
                if xfade_kind is None:
                    continue
                if (
                    str(item.get("from_id")) != first["id"]
                    or str(item.get("to_id")) != second["id"]
                ):
                    continue
                overlap_start = max(first["start_ms"], second["start_ms"])
                overlap_end = min(
                    first["start_ms"] + first["duration_ms"],
                    second["start_ms"] + second["duration_ms"],
                )
                overlap = max(0, overlap_end - overlap_start)
                declared = max(0, int(item.get("duration_ms", overlap)))
                duration = safe_xfade_duration_ms(
                    declared,
                    overlap,
                    first["duration_ms"],
                    second["duration_ms"],
                )
                if duration > 0 and base_ms <= overlap_start:
                    pair_transition = (
                        xfade_kind,
                        duration,
                        max(0, overlap_start - base_ms),
                    )
                break

        parts: List[str] = []
        if pair_transition is not None:
            kind, duration, offset = pair_transition
            for index, clip in enumerate(video):
                filters = _composed_clip_filters(
                    clip,
                    width,
                    height,
                    rate,
                    base_ms,
                    0,
                    0,
                    0,
                    for_xfade=True,
                )
                parts.append(f"[{index}:v]{','.join(filters)}[c{index}]")
            parts.append(
                f"[c0][c1]xfade=transition={kind}:"
                f"duration={duration / 1000.0:.3f}:offset={offset / 1000.0:.3f}[xf]"
            )
            parts.append(f"[xf]{cue_chain}format=rgb24[vout]")
        else:
            parts.append(
                f"color=c=black:s={width}x{height}:r={rate:.6f}:d={window_sec:.3f}[base]"
            )
            current = "base"
            # Stacking follows the UI, same as sequence_renderer export:
            # track_index 0 is the top video row (V2) and must composite
            # last (on top); draw bottom rows (higher track_index) first.
            overlay_order = sorted(
                range(len(video)),
                key=lambda i: (
                    -video[i]["track_index"],
                    video[i]["start_ms"],
                    video[i]["id"],
                ),
            )
            for index in overlay_order:
                clip = video[index]
                fi, fo, pre_roll = clip_fades[clip["id"]]
                filters = _composed_clip_filters(
                    clip,
                    width,
                    height,
                    rate,
                    base_ms,
                    pre_roll,
                    fi,
                    fo,
                )
                label = f"c{index}"
                parts.append(f"[{index}:v]{','.join(filters)}[{label}]")
                # Transform is baked into the per-clip filters (same as
                # sequence_renderer export), so overlay at the origin.
                merged = f"mix{index}"
                parts.append(
                    f"[{current}][{label}]overlay=x=0:y=0:eof_action=pass[{merged}]"
                )
                current = merged
            parts.append(f"[{current}]{cue_chain}format=rgb24[vout]")
        output += ["-filter_complex", ";".join(parts), "-map", "[vout]"]

    output += [
        "-an",
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        *_fps_mode_args(ffmpeg_bin),
        "-t", f"{window_sec:.3f}",
    ]
    if frame_limit is not None and frame_limit > 0:
        output.extend(["-frames:v", str(frame_limit)])
    output.append("pipe:1")

    return PreviewCommand(
        argv=tuple(output),
        width=width,
        height=height,
        fps=rate,
        frame_size=width * height * 3,
        clip_id=video[0]["id"] if len(video) == 1 else "composed",
        source_ms=base_ms,
        duration_ms=window_ms,
        mode=canonical_mode,
    )


def frame_for_position(position_ms: int, fps: float) -> int:
    """Convenience wrapper used by the engine when mapping a seek target."""
    return position_from_frame(position_ms, fps).frame


__all__ = [
    "PreviewCommand",
    "black_frame_bytes",
    "build_composed_preview_command",
    "build_preview_command",
    "frame_for_position",
    "normalize_mode",
    "preview_dimensions",
]
