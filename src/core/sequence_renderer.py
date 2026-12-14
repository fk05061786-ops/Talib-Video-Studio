"""Timeline sequence rendering (Qt-free).

Reads real timeline clip dictionaries, builds one FFmpeg filter graph for every
track, and renders a single MP4 that represents the edited sequence. Invalid
or missing clips are skipped with warnings instead of aborting the render.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from src.core.chroma import build_chroma_filter
from src.core.keyframes import keyframe_entries, keyframe_expression
from src.core.subtitles import normalize_cues
from src.core.grading import build_grade_filter, build_lut_filter, normalize_grade
from src.core.media_probe import has_audio
from src.core.text_styles import TextStyle, build_drawtext, strip_fontweight, style_from_dict
from src.core.transitions import (
    safe_xfade_duration_ms,
    transition_fade_map,
    video_transition_fade_map,
    xfade_type_for,
)
from src.core.audio_fx import (
    DENOISE_STRENGTH_DEFAULT,
    DUCK_AMOUNT_DEFAULT_DB,
    build_audio_fx_filters,
    build_duck_filter,
    clamp_denoise_strength,
    clamp_duck_amount_db,
    clamp_eq_db,
)
from src.core.ffmpeg_capabilities import (
    CRF_CODECS,
    H264_HW_ENCODERS,
    encoder_quality_args,
    resolve_encoder,
)
from src.core.ffmpeg_runner import (
    format_elapsed,
    format_progress_status,
    run_ffmpeg,
)

AUDIO_SAMPLE_RATE = 48000
AUDIO_CHANNELS = 2


@dataclass(frozen=True)
class SequenceClip:
    """A validated clip placed on a timeline track."""

    id: str
    path: Path
    start_ms: int
    duration_ms: int
    in_ms: int
    out_ms: int
    track_index: int
    track_type: str
    speed: float
    volume: float
    opacity: float
    pos_x: int
    pos_y: int
    scale: float = 1.0
    rotation: float = 0.0
    fade_in_ms: int = 0
    fade_out_ms: int = 0
    audio_fade_in_ms: int = 0
    audio_fade_out_ms: int = 0
    xfade_to: Optional[str] = None
    xfade_duration_ms: int = 0
    xfade_type: str = "fade"
    text_style: Optional[Any] = None
    grade: Optional[Any] = None
    chroma: Optional[Any] = None
    lut_path: Optional[str] = None
    keyframes: Optional[Any] = None
    fps: float = 30.0
    smooth_slowmo: bool = False
    denoise_enabled: bool = False
    denoise_strength: float = DENOISE_STRENGTH_DEFAULT
    eq_bass_db: float = 0.0
    eq_mid_db: float = 0.0
    eq_treble_db: float = 0.0
    duck_under_dialogue: bool = False
    duck_amount_db: float = DUCK_AMOUNT_DEFAULT_DB

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms

    @property
    def source_seconds(self) -> float:
        return max(0.001, (self.out_ms - self.in_ms) / 1000.0)

    @property
    def output_seconds(self) -> float:
        return self.source_seconds / self.speed


def _num(value: Any, default: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if result == result and abs(result) != float("inf") else default


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def normalize_clips(
    clips: Sequence[Dict[str, Any]],
    muted_tracks: Sequence[int] = (),
    transitions: Optional[Sequence[Dict[str, Any]]] = None,
    defaults: Optional[Dict[str, Any]] = None,
    track_types: Optional[Dict[int, str]] = None,
    ffprobe_bin: str = "ffprobe",
    solo_tracks: Sequence[int] = (),
    hidden_tracks: Sequence[int] = (),
) -> Tuple[List[SequenceClip], List[str]]:
    """Validate timeline clips; return usable clips and warning messages.

    Solo: when ``solo_tracks`` is non-empty, audio-track clips on tracks
    outside the solo set are skipped (only soloed audio tracks sound;
    video tracks are unaffected). Muted and hidden tracks are always
    skipped (a hidden track contributes neither picture nor sound).
    """
    defaults = defaults or {}
    track_types = track_types or {}
    muted = set(int(index) for index in muted_tracks)
    hidden = set(int(index) for index in hidden_tracks)
    solo = set(int(index) for index in solo_tracks)
    # Phase W2: video fades only cover blend-like kinds (the overlay
    # fallback approximates those with alpha fades); audio fades cover
    # every supported kind. Legacy crossfade/dissolve behave as before.
    fade_map: Dict[str, Tuple[int, int]] = transition_fade_map(transitions)
    video_fade_map: Dict[str, Tuple[int, int]] = video_transition_fade_map(
        transitions
    )
    xfade_map: Dict[str, Tuple[str, int, str]] = {}
    for transition in transitions or ():
        xfade_type = xfade_type_for(transition.get("kind", "crossfade"))
        if xfade_type is None:
            continue
        duration = max(0, int(transition.get("duration_ms", 0)))
        if duration <= 0:
            continue
        from_id = str(transition.get("from_id", ""))
        to_id = str(transition.get("to_id", ""))
        if from_id and to_id:
            xfade_map[from_id] = (to_id, duration, xfade_type)

    usable: List[SequenceClip] = []
    warnings: List[str] = []
    for index, data in enumerate(clips):
        source = str(data.get("path", "") or "")
        clip_id = str(data.get("id", f"clip_{index}"))
        if not source or not Path(source).is_file():
            warnings.append(f"Skipped clip '{clip_id}': media not found ({source})")
            continue
        track = int(_num(data.get("track_index", 0), 0))
        if track in muted:
            warnings.append(f"Skipped clip '{clip_id}': track {track} is muted")
            continue
        if track in hidden:
            warnings.append(f"Skipped clip '{clip_id}': track {track} is hidden")
            continue
        if (
            solo
            and track not in solo
            and str(track_types.get(track, "video")) == "audio"
        ):
            warnings.append(
                f"Skipped clip '{clip_id}': track {track} is not soloed"
            )
            continue
        in_ms = max(0, int(_num(data.get("in_point_ms", 0), 0)))
        out_ms = int(_num(data.get("out_point_ms", 0), 0))
        duration_ms = int(_num(data.get("duration", data.get("duration_ms", 0)), 0))
        speed = _num(data.get("speed", defaults.get("speed", 1.0)), 1.0)
        if speed <= 0:
            warnings.append(f"Clip '{clip_id}': invalid speed {speed}, using 1.0")
            speed = 1.0
        speed = max(0.25, min(4.0, speed))
        if out_ms <= in_ms:
            if duration_ms > 0:
                out_ms = in_ms + duration_ms
        if out_ms > in_ms and duration_ms <= 0:
            # Span-only clips: derive duration from in/out points + speed.
            duration_ms = int((out_ms - in_ms) / speed)
        if out_ms <= in_ms or duration_ms <= 0:
            warnings.append(f"Skipped clip '{clip_id}': invalid duration or in/out points")
            continue
        expected = (out_ms - in_ms) / speed
        if abs(expected - duration_ms) > max(50, duration_ms * 0.1):
            warnings.append(
                f"Clip '{clip_id}': duration {duration_ms} ms disagrees with "
                f"in/out and speed; using {int(expected)} ms"
            )
            duration_ms = int(expected)
        start_ms = max(0, int(_num(data.get("start", data.get("start_ms", 0)), 0)))
        fade_in, fade_out = video_fade_map.get(clip_id, (0, 0))
        audio_t_fade_in, audio_t_fade_out = fade_map.get(clip_id, (0, 0))
        # Video fades honor BOTH the transition crossfade and the clip-level
        # Fade In/Fade Out (Effect Controls), clamped to half the clip.
        clip_fade_in = max(0, int(_num(data.get("fade_in_ms", 0), 0)))
        clip_fade_out = max(0, int(_num(data.get("fade_out_ms", 0), 0)))
        fade_out = min(max(fade_out, clip_fade_out), duration_ms // 2)
        fade_in = min(max(fade_in, clip_fade_in), duration_ms // 2)
        # Audio fades merge the same clip-level fades with the full
        # transition map (every kind), so a transition no longer doubles
        # the level. For legacy crossfade/dissolve these equal the video
        # values, exactly as before Phase W2.
        audio_fade_out = min(
            max(audio_t_fade_out, clip_fade_out), duration_ms // 2
        )
        audio_fade_in = min(
            max(audio_t_fade_in, clip_fade_in), duration_ms // 2
        )
        xfade_to, xfade_ms, xfade_type = xfade_map.get(
            clip_id, (None, 0, "fade")
        )
        # Per-clip title precedence (C2): an explicit clip text_style
        # wins, then the clip's text_overlay title, then the global
        # export text from defaults.
        text_style = data.get("text_style")
        if text_style is None and data.get("text_overlay"):
            text_style = {"text": data["text_overlay"]}
        if text_style is None:
            text_style = defaults.get("text_style")
        usable.append(
            SequenceClip(
                id=clip_id,
                path=Path(source),
                start_ms=start_ms,
                duration_ms=duration_ms,
                in_ms=in_ms,
                out_ms=out_ms,
                track_index=track,
                track_type=track_types.get(track, "video"),
                speed=speed,
                volume=max(0.0, _num(data.get("volume", defaults.get("volume", 1.0)), 1.0)),
                opacity=min(1.0, max(0.0, _num(data.get("opacity", 1.0), 1.0))),
                pos_x=int(_num(data.get("pos_x", 0), 0)),
                pos_y=int(_num(data.get("pos_y", 0), 0)),
                scale=max(
                    0.1,
                    min(
                        4.0,
                        _num(data.get("scale", defaults.get("scale", 1.0)), 1.0),
                    ),
                ),
                rotation=max(
                    -360.0,
                    min(
                        360.0,
                        _num(
                            data.get("rotation", defaults.get("rotation", 0.0)),
                            0.0,
                        ),
                    ),
                ),
                fade_in_ms=fade_in,
                fade_out_ms=fade_out,
                audio_fade_in_ms=audio_fade_in,
                audio_fade_out_ms=audio_fade_out,
                xfade_to=xfade_to,
                xfade_duration_ms=xfade_ms,
                xfade_type=xfade_type,
                text_style=text_style,
                grade=data.get("grade", defaults.get("grade")),
                chroma=data.get("chroma", defaults.get("chroma")),
                lut_path=data.get("lut_path", defaults.get("lut_path")),
                keyframes=data.get("keyframes", defaults.get("keyframes")),
                fps=max(1.0, _num(data.get("fps", defaults.get("fps", 30)), 30.0)),
                smooth_slowmo=_as_bool(
                    data.get(
                        "smooth_slowmo", defaults.get("smooth_slowmo", False)
                    )
                ),
                denoise_enabled=_as_bool(
                    data.get(
                        "denoise_enabled",
                        defaults.get("denoise_enabled", False),
                    )
                ),
                denoise_strength=clamp_denoise_strength(
                    _num(
                        data.get(
                            "denoise_strength",
                            defaults.get(
                                "denoise_strength", DENOISE_STRENGTH_DEFAULT
                            ),
                        ),
                        DENOISE_STRENGTH_DEFAULT,
                    )
                ),
                eq_bass_db=clamp_eq_db(
                    _num(
                        data.get(
                            "eq_bass_db", defaults.get("eq_bass_db", 0.0)
                        ),
                        0.0,
                    )
                ),
                eq_mid_db=clamp_eq_db(
                    _num(
                        data.get("eq_mid_db", defaults.get("eq_mid_db", 0.0)),
                        0.0,
                    )
                ),
                eq_treble_db=clamp_eq_db(
                    _num(
                        data.get(
                            "eq_treble_db", defaults.get("eq_treble_db", 0.0)
                        ),
                        0.0,
                    )
                ),
                duck_under_dialogue=_as_bool(
                    data.get(
                        "duck_under_dialogue",
                        defaults.get("duck_under_dialogue", False),
                    )
                ),
                duck_amount_db=clamp_duck_amount_db(
                    _num(
                        data.get(
                            "duck_amount_db",
                            defaults.get(
                                "duck_amount_db", DUCK_AMOUNT_DEFAULT_DB
                            ),
                        ),
                        DUCK_AMOUNT_DEFAULT_DB,
                    )
                ),
            )
        )
    usable.sort(key=lambda clip: (clip.track_index, clip.start_ms, clip.id))
    usable = _clamp_transition_overlaps(usable, xfade_map)
    return usable, warnings


def build_xfade_filter(transition_type: str, duration_ms: int, offset_ms: int) -> str:
    """Return one FFmpeg ``xfade`` filter body (Phase W2 builder).

    The duration has already been clamped by the caller (see
    ``safe_xfade_duration_ms``); this helper only formats it.
    """
    kind = xfade_type_for(transition_type) or "fade"
    return (
        f"xfade=transition={kind}:"
        f"duration={max(0, int(duration_ms)) / 1000.0:.3f}:"
        f"offset={max(0, int(offset_ms)) / 1000.0:.3f}"
    )


def build_acrossfade_filter(duration_ms: int) -> str:
    """Return one FFmpeg ``acrossfade`` filter body (Phase W2 builder)."""
    return f"acrossfade=d={max(0, int(duration_ms)) / 1000.0:.3f}"


def _clamp_transition_overlaps(
    usable: List[SequenceClip], xfade_map: Dict[str, Tuple[str, int, str]]
) -> List[SequenceClip]:
    """Shorten transition durations that exceed the real clip overlap.

    The preview clamps a crossfade to the overlap of the two clips; the
    export must do the same or both paths show a different transition.
    Phase W2 also clamps strictly below ``min(clipA, clipB)`` duration so
    FFmpeg ``xfade`` can never error on a too-long transition.
    """
    by_id = {clip.id: clip for clip in usable}
    clamped: List[SequenceClip] = []
    for clip in usable:
        target = xfade_map.get(clip.id)
        if target is None:
            clamped.append(clip)
            continue
        to_id, duration, xfade_type = target
        following = by_id.get(to_id)
        if following is None:
            clamped.append(clip)
            continue
        overlap = (
            min(clip.end_ms, following.end_ms)
            - max(clip.start_ms, following.start_ms)
        )
        new_duration = safe_xfade_duration_ms(
            duration, overlap, clip.duration_ms, following.duration_ms
        )
        xfade_map[clip.id] = (to_id, new_duration, xfade_type)
        clamped.append(
            replace(
                clip,
                xfade_duration_ms=new_duration,
                xfade_type=xfade_type_for(xfade_type) or "fade",
            )
        )
    return clamped


def _shift_text_style(style: Any, delta_sec: float) -> Any:
    """Shift a text style's timed window by ``delta_sec`` seconds."""
    if style is None or not delta_sec:
        return style
    if isinstance(style, dict):
        shifted = dict(style)
        for key in ("start_sec", "end_sec"):
            value = shifted.get(key)
            if value is not None:
                shifted[key] = max(0.0, float(value) + delta_sec)
        return shifted
    if isinstance(style, TextStyle):
        changes: Dict[str, Any] = {}
        if style.start_sec is not None:
            changes["start_sec"] = max(0.0, style.start_sec + delta_sec)
        if style.end_sec is not None:
            changes["end_sec"] = max(0.0, style.end_sec + delta_sec)
        return replace(style, **changes) if changes else style
    return style


def apply_export_range(
    clips: Sequence[SequenceClip],
    range_in_ms: Optional[int] = None,
    range_out_ms: Optional[int] = None,
) -> List[SequenceClip]:
    """Slice clips to the timeline export range ``[in, out)`` and rebase.

    Clips outside the range are dropped; partially covered clips are
    trimmed (head cuts advance the source in-point by the cut amount
    times the clip speed) and shifted so the range starts at zero.
    Fades at a cut edge are dropped, and if anything was cut or dropped
    all crossfades are dropped too (their overlaps no longer hold).
    An absent or invalid range returns the clips unchanged.
    """
    if range_in_ms is None or range_out_ms is None:
        return list(clips)
    try:
        range_in = max(0, int(range_in_ms))
        range_out = int(range_out_ms)
    except (TypeError, ValueError):
        return list(clips)
    if range_out <= range_in:
        return list(clips)

    sliced: List[SequenceClip] = []
    any_cut = False
    for clip in clips:
        if clip.end_ms <= range_in or clip.start_ms >= range_out:
            any_cut = True
            continue
        head_cut = max(0, range_in - clip.start_ms)
        tail_cut = max(0, clip.end_ms - range_out)
        if head_cut or tail_cut:
            any_cut = True
        duration_ms = clip.duration_ms - head_cut - tail_cut
        if duration_ms <= 0:
            continue
        sliced.append(
            replace(
                clip,
                start_ms=clip.start_ms + head_cut - range_in,
                duration_ms=duration_ms,
                in_ms=clip.in_ms + int(round(head_cut * clip.speed)),
                fade_in_ms=0 if head_cut else clip.fade_in_ms,
                fade_out_ms=0 if tail_cut else clip.fade_out_ms,
                audio_fade_in_ms=0 if head_cut else clip.audio_fade_in_ms,
                audio_fade_out_ms=0 if tail_cut else clip.audio_fade_out_ms,
                text_style=_shift_text_style(
                    clip.text_style, -range_in / 1000.0
                )
                if range_in
                else clip.text_style,
            )
        )
    if any_cut:
        sliced = [
            replace(clip, xfade_to=None, xfade_duration_ms=0) for clip in sliced
        ]
    return sliced


def _atempo_filters(speed: float) -> List[str]:
    """Chain atempo filters for speeds outside the native 0.5-2.0 range."""
    filters: List[str] = []
    if speed <= 0 or speed != speed or speed == float("inf") or speed == float("-inf"):
        return filters
    remaining = speed
    while remaining > 2.0 + 1e-6:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5 - 1e-6:
        filters.append("atempo=0.5")
        remaining /= 0.5
    if abs(remaining - 1.0) > 1e-6:
        filters.append(f"atempo={remaining:.6f}")
    return filters


# Public alias for callers/tests (Phase W1); behaviour identical.
atempo_filters = _atempo_filters
build_atempo_chain = _atempo_filters

# Audio FX builders (Phase W3), re-exported for callers/tests.
from src.core.audio_fx import (  # noqa: E402
    build_3band_eq_filters,
    build_denoise_filter,
    build_eq_filters,
    build_equalizer_filters,
    denoise_params_for_strength,
    preview_audio_fx_filters,
)


def _style_filter(
    style: Any, drawtext: bool = True, time_shift: float = 0.0
) -> str:
    if style is None:
        return ""
    resolved = style_from_dict(style) if isinstance(style, dict) else style
    if not isinstance(resolved, TextStyle) or not resolved.text:
        return ""
    if not drawtext:
        return ""
    if (
        time_shift
        and resolved.start_sec is not None
        and resolved.end_sec is not None
        and resolved.end_sec > resolved.start_sec
    ):
        start = max(0.0, resolved.start_sec + time_shift)
        end = resolved.end_sec + time_shift
        if end <= 0:
            return ""
        resolved = replace(resolved, start_sec=start, end_sec=end)
    return strip_fontweight(build_drawtext(resolved))


def _transform_filters(
    width: int,
    height: int,
    scale: float,
    pos_x: int,
    pos_y: int,
    rotation_deg: float,
) -> List[str]:
    """Scale/rotate/position stage after the aspect-fit scale.

    Identity values reproduce the historical centred pad exactly.
    Otherwise a percentage scale and/or rotation (growing the frame
    box) runs first, then a centre+offset crop/pad pair: the crop
    handles overflow when the transformed frame is larger than the
    canvas, the pad handles letterboxed frames. ``pos_x``/``pos_y``
    are pixel offsets from the centred placement. Mirrored in
    ``preview_command._transform_filters`` — keep both in sync.
    """
    try:
        scale = float(scale)
    except (TypeError, ValueError):
        scale = 1.0
    try:
        rotation_deg = float(rotation_deg)
    except (TypeError, ValueError):
        rotation_deg = 0.0
    px = int(pos_x or 0)
    py = int(pos_y or 0)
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


def _animated_transform_filters(clip, width, height, absolute):
    scale_entries = keyframe_entries(clip.keyframes, "scale")
    posx_entries = keyframe_entries(clip.keyframes, "pos_x")
    posy_entries = keyframe_entries(clip.keyframes, "pos_y")
    if not scale_entries and not posx_entries and not posy_entries:
        return _transform_filters(
            width, height, clip.scale, clip.pos_x, clip.pos_y, clip.rotation
        )
    # Animated path (F2 v2): normalise to the exact canvas first with
    # the static crop/pad formulas, then zoompan on the supersampled
    # canvas frame. zoompan's window is in_w/zoom in INPUT coordinates,
    # so z must be the scale value itself (not value*supersample), and
    # s must be the literal supersampled size (default s=hd720 would
    # squeeze the aspect; 'iw:ih'/'iwxih' do not parse as image_size).
    # zoompan clamps zoom<1 to the full-frame window, so an animated
    # scale below 1.0 renders as 1.0; static scale<1 is unaffected
    # (it takes the plain scale filter branch below).
    out = []
    if not scale_entries and clip.scale != 1.0:
        out.append(f"scale=iw*{clip.scale:.6f}:ih*{clip.scale:.6f}")
    if clip.rotation:
        rad = math.radians(clip.rotation)
        out.append(
            f"rotate={rad:.6f}:"
            f"ow=iw*abs(cos({rad:.6f}))+ih*abs(sin({rad:.6f})):"
            f"oh=iw*abs(sin({rad:.6f}))+ih*abs(cos({rad:.6f})):"
            f"fillcolor=black"
        )
    _px = 0 if (posx_entries or posy_entries) else int(clip.pos_x or 0)
    _py = 0 if (posx_entries or posy_entries) else int(clip.pos_y or 0)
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
        rate = 1.0 / max(0.001, float(clip.fps or 30.0) * float(clip.speed or 1.0))
        expr = keyframe_expression(
            scale_entries, var="in", offset=0.0, rate=rate, escape_commas=True
        )
        out.append("scale=iw*4:ih*4")
        out.append(
            "zoompan=z='max(1\\,(" + expr + "))':"
            "x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d=1:"
            f"s={width * 4}x{height * 4}"
        )
        out.append("scale=iw/4:ih/4")
    if posx_entries or posy_entries:
        offset = -clip.start_ms / 1000.0 if absolute else 0.0
        expr_x = (
            keyframe_expression(posx_entries, var="t", offset=offset, escape_commas=True)
            if posx_entries
            else f"{int(clip.pos_x):.6f}"
        )
        expr_y = (
            keyframe_expression(posy_entries, var="t", offset=offset, escape_commas=True)
            if posy_entries
            else f"{int(clip.pos_y):.6f}"
        )
        mx = (
            int(math.ceil(max(abs(float(e.value)) for e in posx_entries)))
            if posx_entries
            else abs(int(clip.pos_x or 0))
        )
        my = (
            int(math.ceil(max(abs(float(e.value)) for e in posy_entries)))
            if posy_entries
            else abs(int(clip.pos_y or 0))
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
    # No pos keyframes: the canvas crop/pad above already applied the
    # static pos offsets.
    return out


def _subtitle_filters(cues, time_shift=0.0):
    out = []
    for cue in normalize_cues(cues):
        style = cue.get("style") or {}
        rendered = _style_filter(
            {
                "text": str(cue.get("text", "")).replace("\n", " "),
                "position": str(style.get("position", "bottom")),
                "size": int(style.get("font_size", 48) or 48),
                "color": str(style.get("color", "white")),
                "start_sec": float(cue.get("start_ms", 0) or 0) / 1000.0,
                "end_sec": float(cue.get("end_ms", 0) or 0) / 1000.0,
            },
            time_shift=time_shift,
        )
        if rendered:
            out.append(rendered)
    return out


def _clip_video_filters(
    clip: SequenceClip,
    width: int,
    height: int,
    absolute: bool = True,
    with_fades: bool = True,
    skip_fade_out: bool = False,
    time_shift: float = 0.0,
    premultiply: bool = False,
) -> List[str]:
    offset = f"+{clip.start_ms / 1000.0:.3f}/TB" if absolute else ""
    filters = [f"setpts=(PTS-STARTPTS)/{clip.speed:.6f}{offset}"]
    # Phase W1 smooth slow-motion (export only): interpolate frames on
    # the slowed timestamps so motion stays smooth at the source rate.
    # Identity cases (speed >= 1.0 or flag off) emit no extra filter.
    if getattr(clip, "smooth_slowmo", False) and clip.speed < 1.0:
        _fps = max(1.0, float(getattr(clip, "fps", 30.0) or 30.0))
        filters.append(
            f"minterpolate=fps={_fps:g}:mi_mode=mci:mc_mode=aobmc:"
            f"me_mode=bidir:vsbmc=1"
        )
    chroma_filter = build_chroma_filter(clip.chroma)
    if chroma_filter:
        filters.append(chroma_filter)
    grade_filter = build_grade_filter(normalize_grade(clip.grade))
    if grade_filter:
        filters.append(grade_filter)
    lut_filter = build_lut_filter(clip.lut_path)
    if lut_filter:
        filters.append(lut_filter)
    filters.append(
        f"scale={width}:{height}:force_original_aspect_ratio=decrease"
    )
    filters.extend(_animated_transform_filters(clip, width, height, absolute))
    drawtext = _style_filter(clip.text_style, time_shift=time_shift)
    if drawtext:
        filters.append(drawtext)
    opacity_entries = keyframe_entries(clip.keyframes, "opacity")
    if opacity_entries:
        _off = -clip.start_ms / 1000.0 if absolute else 0.0
        _expr = keyframe_expression(
            opacity_entries, var="T", offset=_off, escape_commas=True
        )
        if premultiply:
            filters.append(
                f"format=gbrp,geq=r='r(X\\,Y)*({_expr})':"
                f"g='g(X\\,Y)*({_expr})':b='b(X\\,Y)*({_expr})'"
            )
        else:
            filters.append(
                f"format=rgba,geq=r='r(X\\,Y)':g='g(X\\,Y)':b='b(X\\,Y)':"
                f"a='alpha(X\\,Y)*({_expr})',format=rgba"
            )
    elif clip.opacity < 1.0:
        if premultiply:
            # ``xfade`` has no alpha channel, so dim the RGB planes instead;
            # an RGBA alpha channel would be dropped by the pixel format.
            filters.append(
                f"format=gbrp,colorchannelmixer=rr={clip.opacity:.3f}:"
                f"gg={clip.opacity:.3f}:bb={clip.opacity:.3f}"
            )
        else:
            filters.append(f"format=rgba,colorchannelmixer=aa={clip.opacity:.3f}")
    if with_fades and (clip.fade_in_ms > 0 or clip.fade_out_ms > 0):
        if clip.opacity >= 1.0 and not opacity_entries:
            filters.append("format=yuva420p")
        base_sec = clip.start_ms / 1000.0 if absolute else 0.0
        if clip.fade_in_ms > 0:
            filters.append(
                f"fade=t=in:st={base_sec:.3f}:"
                f"d={clip.fade_in_ms / 1000.0:.3f}:alpha=1"
            )
        if clip.fade_out_ms > 0 and not skip_fade_out:
            start = base_sec + (
                clip.duration_ms - clip.fade_out_ms
            ) / 1000.0
            filters.append(
                f"fade=t=out:st={start:.3f}:"
                f"d={clip.fade_out_ms / 1000.0:.3f}:alpha=1"
            )
    return filters


def _clip_audio_fx_filters(clip: SequenceClip) -> List[str]:
    return build_audio_fx_filters(
        clip.denoise_enabled,
        clip.denoise_strength,
        clip.eq_bass_db,
        clip.eq_mid_db,
        clip.eq_treble_db,
    )


def _clip_audio_filters(
    clip: SequenceClip, absolute: bool = True, total_sec: Optional[float] = None
) -> List[str]:
    filters = ["asetpts=PTS-STARTPTS"]
    filters.extend(_atempo_filters(clip.speed))
    filters.extend(_clip_audio_fx_filters(clip))
    if clip.volume != 1.0:
        filters.append(f"volume={clip.volume:.3f}")
    if clip.audio_fade_in_ms > 0:
        filters.append(
            f"afade=t=in:st=0:d={clip.audio_fade_in_ms / 1000.0:.3f}"
        )
    if clip.audio_fade_out_ms > 0:
        start = max(
            0.0, (clip.duration_ms - clip.audio_fade_out_ms) / 1000.0
        )
        filters.append(
            f"afade=t=out:st={start:.3f}:"
            f"d={clip.audio_fade_out_ms / 1000.0:.3f}"
        )
    if absolute:
        filters.append(f"adelay={clip.start_ms}:all=1")
        # FFmpeg 9.1 amix mishandles adelay lanes whose first PTS is the
        # delay: the mix ends at the smallest delay (e.g. 0.51 s of
        # silence for a trimmed first clip). Rebase the lane onto a
        # sample-count timeline starting at 0 (leading silence becomes
        # real samples) and pad it to the full timeline length, so
        # every amix input has identical length and start PTS.
        filters.append("asetpts=N/SR/TB")
        if total_sec is not None:
            filters.append(f"apad=whole_dur={total_sec:.3f}")
    return filters


def _normalized_path(path: Any) -> str:
    """Normalized path key for paired-import matching (same file on V+A)."""
    try:
        return str(Path(str(path)).resolve()).lower()
    except Exception:
        return str(path or "").lower()


def build_sequence_command(
    clips: Sequence[SequenceClip],
    output: str | Path,
    fps: float = 30,
    resolution: str = "1920x1080",
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe",
    audio_clips: Optional[Dict[str, bool]] = None,
    options: Optional[Dict[str, Any]] = None,
    include_video_audio: bool = True,
    exclude_video_audio_paths: Optional[Sequence[Any]] = None,
) -> Tuple[List[str], float]:
    """Build the FFmpeg command for a validated list of timeline clips.

    A video clip's embedded audio is kept out of the mix when
    ``include_video_audio=False`` or when the clip's path is in
    ``exclude_video_audio_paths`` (the same file also sits on an audio
    track — a paired import): including it would double the audio, and
    muting the audio track must silence the export. A *different* file
    on an audio track (e.g. separate music) is not paired, so the video
    clip's own sound stays audible.
    """
    options = options or {}
    audio_clips = audio_clips or {}
    audio_only = bool(options.get("audio_only"))
    cue_filters: List[str] = []
    if not audio_only and options.get("subtitle_cues"):
        cue_filters = _subtitle_filters(options.get("subtitle_cues") or [])
    try:
        width, height = (int(part) for part in str(resolution).lower().split("x"))
    except (ValueError, TypeError):
        raise ValueError(f"Invalid resolution '{resolution}'")
    if width <= 0 or height <= 0 or width % 2 or height % 2:
        raise ValueError(f"Invalid resolution '{resolution}'")
    if not clips:
        raise ValueError("No valid timeline clips to render")

    total_ms = max(int(clip.end_ms) for clip in clips)
    total_sec = max(0.1, total_ms / 1000.0)
    rate = max(1.0, float(_num(fps, 30)))

    cmd: List[str] = [str(ffmpeg_bin), "-y"]
    for clip in clips:
        cmd.extend(
            [
                "-ss", f"{clip.in_ms / 1000.0:.3f}",
                "-t", f"{clip.source_seconds:.3f}",
                "-i", str(clip.path),
            ]
        )

    parts: List[str] = []
    video_tracks: Dict[int, List[int]] = {}
    video_ids = {clip.id for clip in clips if clip.track_type != "audio"}
    for index, clip in enumerate(clips):
        if clip.track_type != "audio":
            video_tracks.setdefault(clip.track_index, []).append(index)

    track_indexes = sorted(video_tracks)
    use_xfade = False
    if len(track_indexes) == 1:
        ordered = [clips[i] for i in video_tracks[track_indexes[0]]]
        use_xfade = len(ordered) > 1 and all(
            first.xfade_to == second.id and first.xfade_duration_ms > 0
            for first, second in zip(ordered, ordered[1:])
        )

    if audio_only:
        pass
    elif use_xfade:
        indexes = video_tracks[track_indexes[0]]
        ordered = [clips[i] for i in indexes]
        labels: List[str] = []
        for step, index in enumerate(indexes):
            label = f"v{index}"
            filters = _clip_video_filters(
                clips[index],
                width,
                height,
                absolute=False,
                with_fades=False,
                time_shift=-clips[index].start_ms / 1000.0,
                premultiply=True,
            )
            parts.append(f"[{index}:v]{','.join(filters)},format=yuv420p[{label}]")
            labels.append(label)
        current = labels[0]
        for step in range(1, len(indexes)):
            previous = ordered[step - 1]
            following = ordered[step]
            offset_ms = following.start_ms - ordered[0].start_ms
            output_label = f"xf{step}"
            parts.append(
                f"[{current}][{labels[step]}]"
                f"{build_xfade_filter(previous.xfade_type, previous.xfade_duration_ms, offset_ms)}"
                f"[{output_label}]"
            )
            current = output_label
        first_start = ordered[0].start_ms / 1000.0
        _cue_chain = ("," + ",".join(cue_filters)) if cue_filters else ""
        parts.append(
            f"[{current}]setpts=PTS+{first_start:.3f}/TB{_cue_chain},format=yuv420p[vout]"
        )
    else:
        parts.append(
            f"color=c=black:s={width}x{height}:r={rate}:d={total_sec:.3f}[base]"
        )
        current = "base"
        # Stacking follows the UI: track_index 0 is the TOP video row
        # (V2), the highest index the bottom video row (V1). Draw the
        # bottom rows first so the top row (track 0) composites last,
        # i.e. on top. Same order as preview_command (see there).
        for step, index in enumerate(
            idx
            for track in sorted(video_tracks, reverse=True)
            for idx in video_tracks[track]
        ):
            clip = clips[index]
            label = f"v{index}"
            filters = _clip_video_filters(
                clip,
                width,
                height,
                skip_fade_out=clip.xfade_to in video_ids,
            )
            parts.append(f"[{index}:v]{','.join(filters)}[{label}]")
            output_label = f"mixv{step}"
            # Transform (scale/position/rotation) is baked into the
            # per-clip filters above, so the frame already sits at its
            # final canvas position; overlay at the origin.
            parts.append(
                f"[{current}][{label}]overlay=x=0:y=0:eof_action=pass"
                f"[{output_label}]"
            )
            current = output_label
        if cue_filters:
            parts.append(f"[{current}]{','.join(cue_filters)}[vout]")
        else:
            parts.append(f"[{current}]null[vout]")

    excluded_video_audio = {
        _normalized_path(p) for p in (exclude_video_audio_paths or ())
    }

    def _mix_has_audio(index: int) -> bool:
        clip = clips[index]
        if clip.track_type != "audio" and (
            not include_video_audio
            or _normalized_path(clip.path) in excluded_video_audio
        ):
            return False
        return bool(audio_clips.get(clip.id, False))

    # Phase W2: in a full single-track xfade chain whose audio mix is
    # exactly the video clips' embedded audio (in chain order), pair the
    # audio with acrossfade. Any other shape keeps the amix path below.
    ordered_indexes = video_tracks[track_indexes[0]] if use_xfade else []
    audio_indexes = [
        index for index in range(len(clips)) if _mix_has_audio(index)
    ]
    use_acrossfade = bool(use_xfade and audio_indexes == ordered_indexes)

    audio_labels: List[str] = []
    _label_clips: List[SequenceClip] = []
    if use_acrossfade:
        labels: List[str] = []
        for position, index in enumerate(ordered_indexes):
            clip = clips[index]
            filters = ["asetpts=PTS-STARTPTS"]
            filters.extend(_atempo_filters(clip.speed))
            filters.extend(_clip_audio_fx_filters(clip))
            if clip.volume != 1.0:
                filters.append(f"volume={clip.volume:.3f}")
            # acrossfade owns the junctions; only the chain ends keep a
            # possible clip-level fade (first clip in / last clip out).
            if position == 0 and clip.audio_fade_in_ms > 0:
                filters.append(
                    f"afade=t=in:st=0:d={clip.audio_fade_in_ms / 1000.0:.3f}"
                )
            if (
                position == len(ordered_indexes) - 1
                and clip.audio_fade_out_ms > 0
            ):
                fade_start = max(
                    0.0,
                    (clip.duration_ms - clip.audio_fade_out_ms) / 1000.0,
                )
                filters.append(
                    f"afade=t=out:st={fade_start:.3f}:"
                    f"d={clip.audio_fade_out_ms / 1000.0:.3f}"
                )
            filters.append(f"aresample={AUDIO_SAMPLE_RATE}")
            filters.append("aformat=sample_fmts=fltp:channel_layouts=stereo")
            label = f"a{index}"
            parts.append(f"[{index}:a]{','.join(filters)}[{label}]")
            labels.append(label)
        current_audio = labels[0]
        for step in range(1, len(ordered_indexes)):
            previous = clips[ordered_indexes[step - 1]]
            output_label = f"axf{step}"
            parts.append(
                f"[{current_audio}][{labels[step]}]"
                f"{build_acrossfade_filter(previous.xfade_duration_ms)}"
                f"[{output_label}]"
            )
            current_audio = output_label
        first_start_ms = clips[ordered_indexes[0]].start_ms
        parts.append(
            f"[{current_audio}]adelay={first_start_ms}:all=1,"
            f"asetpts=N/SR/TB,apad=whole_dur={total_sec:.3f}[amixed]"
        )
        parts.append(
            f"[amixed]atrim=duration={total_sec:.3f},asetpts=PTS-STARTPTS,"
            f"pan=stereo|c0=c0|c1=c0[aout]"
        )
    else:
        for index, clip in enumerate(clips):
            if not _mix_has_audio(index):
                continue
            label = f"a{index}"
            parts.append(
                f"[{index}:a]{','.join(_clip_audio_filters(clip, total_sec=total_sec))}[{label}]"
            )
            audio_labels.append(label)
            _label_clips.append(clip)

    if use_acrossfade:
        pass
    elif audio_labels:
        _duck_pairs = [
            (label, clip)
            for label, clip in zip(audio_labels, _label_clips)
            if clip.duck_under_dialogue
        ]
        _dialogue_labels = [
            label
            for label, clip in zip(audio_labels, _label_clips)
            if not clip.duck_under_dialogue
        ]
        if _duck_pairs and _dialogue_labels:
            # Auto-ducking (W3): dialogue = non-duck lanes (typically A1),
            # music = duck-enabled lanes (typically A2). Split the dialogue
            # mix so one copy drives the sidechains and the other reaches
            # the final mix; each duck lane is compressed by the dialogue.
            if len(_dialogue_labels) == 1:
                _dlg_src = _dialogue_labels[0]
            else:
                _dlg_src = "dialogue_raw"
                parts.append(
                    "".join(f"[{label}]" for label in _dialogue_labels)
                    + f"amix=inputs={len(_dialogue_labels)}:duration=longest:"
                    f"dropout_transition=0:normalize=0[{_dlg_src}]"
                )
            parts.append(f"[{_dlg_src}]asplit=2[dialogue][duckkey]")
            _final_labels = ["dialogue"]
            for _n, (_label, _clip) in enumerate(_duck_pairs):
                _out = f"ducked{_n}"
                parts.append(
                    f"[{_label}][duckkey]{build_duck_filter(_clip.duck_amount_db)}[{_out}]"
                )
                _final_labels.append(_out)
            mixed = "".join(f"[{label}]" for label in _final_labels)
            parts.append(
                f"{mixed}amix=inputs={len(_final_labels)}:duration=longest:"
                f"dropout_transition=0:normalize=0[amixed]"
            )
        else:
            mixed = "".join(f"[{label}]" for label in audio_labels)
            parts.append(
                f"{mixed}amix=inputs={len(audio_labels)}:duration=longest:"
                f"dropout_transition=0:normalize=0[amixed]"
            )
        # pan to stereo at full level: the encoder's auto-inserted swr
        # downmix/upmix normalizes mono sources by -3 dB (1/sqrt(2) per
        # channel), so a 100% export measured 3 dB below the input.
        # pan duplicates/keeps channels at unity (mono->stereo, stereo
        # identity), making 100% equal the input and 50% exactly -6 dB.
        parts.append(
            f"[amixed]atrim=duration={total_sec:.3f},asetpts=PTS-STARTPTS,"
            f"pan=stereo|c0=c0|c1=c0[aout]"
        )
    else:
        parts.append(
            f"anullsrc=r={AUDIO_SAMPLE_RATE}:cl=stereo,"
            f"atrim=duration={total_sec:.3f}[aout]"
        )

    cmd.extend(["-filter_complex", ";".join(parts)])
    if audio_only:
        cmd.extend(["-map", "[aout]", "-vn"])
    else:
        cmd.extend(["-map", "[vout]", "-map", "[aout]"])
    cmd.extend(["-t", f"{total_sec:.3f}", "-r", str(rate)])
    cmd.extend(["-c:a", str(options.get("audio_codec") or "aac")])
    cmd.extend(["-b:a", str(options.get("audio_bitrate") or "128k")])
    cmd.extend(["-ar", str(AUDIO_SAMPLE_RATE), "-ac", str(AUDIO_CHANNELS)])
    if audio_only:
        cmd.append(str(output))
        return cmd, total_sec
    codec = str(options.get("codec") or "libx264")
    cmd.extend(["-c:v", codec])
    if codec in H264_HW_ENCODERS:
        # W4: GPU hardware encoders take their own quality flags.
        cmd.extend(
            encoder_quality_args(
                codec,
                bitrate=options.get("video_bitrate"),
                crf=options.get("crf"),
                preset=options.get("encoder_preset"),
            )
        )
    else:
        if options.get("encoder_preset") and codec in ("libx264", "libx265"):
            cmd.extend(["-preset", str(options["encoder_preset"])])
        if options.get("video_bitrate"):
            cmd.extend(["-b:v", str(options["video_bitrate"])])
        else:
            crf = options.get("crf")
            if crf is not None and codec in CRF_CODECS:
                cmd.extend(["-crf", str(int(crf))])
            else:
                cmd.extend(["-crf", "23"])
    cmd.extend(["-pix_fmt", str(options.get("pixel_format") or "yuv420p")])
    if Path(str(output)).suffix.lower() in (".mp4", ".mov", ".m4v"):
        cmd.extend(["-movflags", "+faststart"])
    cmd.append(str(output))
    return cmd, total_sec


def _codec_from_command(command: Sequence[str]) -> str:
    """Return the ``-c:v`` value in a built command (``""`` when absent)."""
    for index, token in enumerate(command):
        if token == "-c:v" and index + 1 < len(command):
            return str(command[index + 1])
    return ""


class SequenceRenderer:
    """Validate then render a timeline to a single MP4."""

    def __init__(self, ffmpeg_bin: str = "ffmpeg", ffprobe_bin: str = "ffprobe"):
        self.ffmpeg_bin = str(ffmpeg_bin)
        self.ffprobe_bin = str(ffprobe_bin)

    def prepare(
        self,
        clips: Sequence[Dict[str, Any]],
        output: str | Path,
        fps: float = 30,
        resolution: str = "1920x1080",
        transitions: Optional[Sequence[Dict[str, Any]]] = None,
        muted_tracks: Sequence[int] = (),
        defaults: Optional[Dict[str, Any]] = None,
        track_types: Optional[Dict[int, str]] = None,
        options: Optional[Dict[str, Any]] = None,
        solo_tracks: Sequence[int] = (),
        range_in_ms: Optional[int] = None,
        range_out_ms: Optional[int] = None,
        hidden_tracks: Sequence[int] = (),
    ) -> Tuple[Optional[List[str]], float, List[str]]:
        """Return ``(command, duration, warnings)`` or an error via warnings."""
        usable, warnings = normalize_clips(
            clips,
            muted_tracks=muted_tracks,
            transitions=transitions,
            defaults=defaults,
            track_types=track_types,
            ffprobe_bin=self.ffprobe_bin,
            solo_tracks=solo_tracks,
            hidden_tracks=hidden_tracks,
        )
        if not usable:
            return None, 0.0, warnings or ["No valid timeline clips to render"]
        usable = apply_export_range(usable, range_in_ms, range_out_ms)
        if not usable:
            return None, 0.0, warnings + [
                "Export range contains no clips; adjust Set In/Set Out"
            ]
        target = Path(output)
        for clip in usable:
            if Path(clip.path).resolve() == target.resolve():
                return None, 0.0, warnings + [
                    f"Output path must differ from the input clip: {clip.path}"
                ]
        options = dict(options or {})
        if options.get("subtitle_cues") and range_in_ms:
            _shifted = []
            for _cue in normalize_cues(options.get("subtitle_cues") or []):
                _s = int(_cue["start_ms"]) - int(range_in_ms)
                _e = int(_cue["end_ms"]) - int(range_in_ms)
                if _e <= 0:
                    continue
                _shifted.append({**_cue, "start_ms": max(0, _s), "end_ms": _e})
            options["subtitle_cues"] = _shifted
        codec, note = resolve_encoder(self.ffmpeg_bin, options.get("codec"))
        if codec:
            options["codec"] = codec
        if note:
            warnings.append(note)
        audio_clips = {
            clip.id: has_audio(clip.path, self.ffprobe_bin) for clip in usable
        }
        # Decide from the RAW timeline (pre-mute-filter): a video clip's
        # embedded audio is suppressed only when the SAME file also sits
        # on an audio track (paired import — including it would double
        # the audio, and muting that audio track must silence it). A
        # different file on an audio track (separate music) must not
        # silence the video clip's own sound, so only muted tracks go
        # silent. Video-only timelines keep the embedded-audio fallback.
        types = dict(track_types or {})
        paired_audio_paths = {
            _normalized_path(item.get("path"))
            for item in (clips or ())
            if item.get("path")
            and str(types.get(int(_num(item.get("track_index", 0), 0)), "video"))
            == "audio"
        }
        try:
            command, duration = build_sequence_command(
                usable,
                output,
                fps=fps,
                resolution=resolution,
                ffmpeg_bin=self.ffmpeg_bin,
                ffprobe_bin=self.ffprobe_bin,
                audio_clips=audio_clips,
                options=options,
                include_video_audio=True,
                exclude_video_audio_paths=paired_audio_paths,
            )
        except ValueError as exc:
            return None, 0.0, warnings + [str(exc)]
        return command, duration, warnings

    def render(
        self,
        clips: Sequence[Dict[str, Any]],
        output: str | Path,
        fps: float = 30,
        resolution: str = "1920x1080",
        transitions: Optional[Sequence[Dict[str, Any]]] = None,
        muted_tracks: Sequence[int] = (),
        defaults: Optional[Dict[str, Any]] = None,
        track_types: Optional[Dict[int, str]] = None,
        options: Optional[Dict[str, Any]] = None,
        on_progress: Optional[Callable[[int, str], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
        solo_tracks: Sequence[int] = (),
        range_in_ms: Optional[int] = None,
        range_out_ms: Optional[int] = None,
        hidden_tracks: Sequence[int] = (),
    ) -> Tuple[bool, str]:
        """Render the timeline; return ``(success, message)``."""
        command, duration, warnings = self.prepare(
            clips, output, fps, resolution, transitions, muted_tracks,
            defaults, track_types, options, solo_tracks=solo_tracks,
            range_in_ms=range_in_ms, range_out_ms=range_out_ms,
            hidden_tracks=hidden_tracks,
        )
        if command is None:
            return False, " ".join(warnings)

        target = Path(output)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return False, f"Could not create output directory: {exc}"

        def report(progress) -> None:
            if on_progress is None:
                return
            on_progress(progress.percent, format_progress_status(progress))

        result = run_ffmpeg(
            command,
            target,
            total_sec=duration,
            on_progress=report,
            should_cancel=should_cancel,
            success_message="Timeline export completed successfully.",
        )
        if not result.ok:
            # W4 runtime fallback: a GPU encoder that passed the probe but
            # failed mid-export (driver/device quirks) gets ONE automatic
            # retry with libx264 so the user never loses the export.
            used_codec = _codec_from_command(command)
            cancelled = bool(should_cancel is not None and should_cancel())
            if used_codec in H264_HW_ENCODERS and not cancelled:
                retry_options = {**(options or {}), "codec": "libx264"}
                retry_command, retry_duration, retry_warnings = self.prepare(
                    clips, output, fps, resolution, transitions, muted_tracks,
                    defaults, track_types, retry_options,
                    solo_tracks=solo_tracks,
                    range_in_ms=range_in_ms, range_out_ms=range_out_ms,
                    hidden_tracks=hidden_tracks,
                )
                if retry_command is not None:
                    retry_result = run_ffmpeg(
                        retry_command,
                        target,
                        total_sec=retry_duration,
                        on_progress=report,
                        should_cancel=should_cancel,
                        success_message=(
                            "Timeline export completed successfully."
                        ),
                    )
                    if retry_result.ok:
                        message = retry_result.message + (
                            f" Hardware encoder {used_codec} failed during"
                            " export; automatically retried with libx264"
                            " (CPU)."
                        )
                        if retry_warnings:
                            message += (
                                " Warnings: " + " | ".join(retry_warnings)
                            )
                        message += (
                            f" Elapsed {format_elapsed(retry_result.elapsed)}."
                        )
                        return True, message
                    return False, retry_result.message
            return False, result.message

        message = result.message
        if warnings:
            message += " Warnings: " + " | ".join(warnings)
        message += f" Elapsed {format_elapsed(result.elapsed)}."
        return True, message


__all__ = [
    "SequenceClip",
    "SequenceRenderer",
    "apply_export_range",
    "build_sequence_command",
    "normalize_clips",
    "has_audio",
]
