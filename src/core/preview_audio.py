"""Qt-free preview audio mixing for Talib Video Studio (Phase 3C M4).

Turns the clips active in a preview window into one FFmpeg command that emits
raw interleaved PCM. The same command is used by the Program Monitor audio
path and by headless tests, so preview mixing stays verifiable without Qt.

Phase W3 note: live preview applies the cheap 3-band EQ biquads and
sidechain ducking, but intentionally bypasses the FFT-based ``afftdn``
denoiser for speed; denoise is applied on export (see
:func:`src.core.audio_fx.preview_audio_fx_filters`).
"""

from __future__ import annotations

import threading
from collections import deque
from pathlib import Path
from dataclasses import dataclass
from typing import Any, Deque, List, Mapping, Optional, Sequence, Tuple

from src.core.audio_fx import build_duck_filter, preview_audio_fx_filters
from src.core.media_probe import has_audio
from src.core.preview_timeline import normalize_preview_clips
from src.core.transitions import transition_fade_map

DEFAULT_SAMPLE_RATE = 48000
DEFAULT_CHANNELS = 2


@dataclass(frozen=True)
class AudioSegment:
    """One clip contribution to a preview audio window."""

    clip_id: str
    path: str
    source_start_ms: int
    source_duration_ms: int
    timeline_offset_ms: int
    timeline_duration_ms: int
    speed: float
    gain: float
    fade_in_ms: int
    fade_out_ms: int
    track_index: int
    denoise_enabled: bool = False
    denoise_strength: float = 50.0
    eq_bass_db: float = 0.0
    eq_mid_db: float = 0.0
    eq_treble_db: float = 0.0
    duck_under_dialogue: bool = False
    duck_amount_db: float = -12.0


@dataclass(frozen=True)
class PreviewAudioCommand:
    """A runnable FFmpeg PCM command plus its expected output geometry."""

    argv: Tuple[str, ...]
    sample_rate: int
    channels: int
    window_ms: int
    segment_count: int

    @property
    def bytes_per_frame(self) -> int:
        return self.channels * 2

    @property
    def expected_bytes(self) -> int:
        frames = int(round(self.window_ms / 1000.0 * self.sample_rate))
        return frames * self.bytes_per_frame


class PcmStreamBuffer:
    """Bounded, thread-safe FIFO carrying raw PCM from a decoder to a sink.

    Writers block once ``max_bytes`` is buffered, so a fast FFmpeg process
    cannot grow memory without bound while the audio device consumes at its
    own rate.
    """

    def __init__(self, max_bytes: int = 192000) -> None:
        self.max_bytes = max(1, int(max_bytes))
        self._chunks: Deque[bytes] = deque()
        self._size = 0
        self._closed = False
        self._lock = threading.Condition()

    def write(self, data: bytes) -> bool:
        """Append *data*, blocking while full. Return False if closed."""
        if not data:
            return True
        with self._lock:
            while self._size >= self.max_bytes and not self._closed:
                self._lock.wait(0.1)
            if self._closed:
                return False
            self._chunks.append(bytes(data))
            self._size += len(data)
            self._lock.notify_all()
            return True

    def read(self, max_bytes: int) -> bytes:
        """Remove and return up to *max_bytes* without blocking."""
        with self._lock:
            if max_bytes <= 0 or not self._chunks:
                return b""
            out = bytearray()
            while self._chunks and len(out) < max_bytes:
                chunk = self._chunks[0]
                take = min(len(chunk), max_bytes - len(out))
                out += chunk[:take]
                if take == len(chunk):
                    self._chunks.popleft()
                else:
                    self._chunks[0] = chunk[take:]
                self._size -= take
            self._lock.notify_all()
            return bytes(out)

    def close(self) -> None:
        """Mark closed and wake any blocked writer."""
        with self._lock:
            self._closed = True
            self._lock.notify_all()

    @property
    def buffered_bytes(self) -> int:
        with self._lock:
            return self._size

    @property
    def closed(self) -> bool:
        with self._lock:
            return self._closed


def _probe_has_audio(path: str, ffprobe_bin: str) -> bool:
    return has_audio(path, ffprobe_bin)


def _layout(channels: int) -> str:
    return "stereo" if channels == 2 else "mono"


def _atempo_chain(speed: float) -> List[str]:
    """Return atempo filters for *speed* (atempo is limited to 0.5-2.0)."""
    if speed <= 0:
        speed = 1.0
    if abs(speed - 1.0) < 1e-6:
        return []
    filters: List[str] = []
    remaining = speed
    while remaining > 2.0 + 1e-9:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5 - 1e-9:
        filters.append("atempo=0.5")
        remaining /= 0.5
    filters.append(f"atempo={remaining:.6f}")
    return filters


def _segment_for(
    clip: Mapping[str, Any],
    base_ms: int,
    window_ms: int,
    transition_fade_in_ms: int = 0,
    transition_fade_out_ms: int = 0,
) -> Optional[AudioSegment]:
    clip_start = int(clip["start_ms"])
    clip_end = clip_start + int(clip["duration_ms"])
    overlap_start = max(base_ms, clip_start)
    overlap_end = min(base_ms + window_ms, clip_end)
    if overlap_end <= overlap_start:
        return None

    speed = float(clip["speed"]) if clip["speed"] > 0 else 1.0
    source_start = int(clip["in_point_ms"]) + int(
        round((overlap_start - clip_start) * speed)
    )
    source_remaining = int(clip["out_point_ms"]) - source_start
    if source_remaining <= 0:
        return None

    timeline_span = overlap_end - overlap_start
    source_duration = min(int(round(timeline_span * speed)), source_remaining)
    if source_duration <= 0:
        return None
    timeline_duration = max(1, int(round(source_duration / speed)))

    gain = float(clip["volume"])
    if gain <= 0:
        return None

    fade_in = max(int(clip["fade_in_ms"]), transition_fade_in_ms)
    fade_out = max(int(clip["fade_out_ms"]), transition_fade_out_ms)
    fade_in = fade_in if overlap_start <= clip_start else 0
    fade_out = fade_out if overlap_end >= clip_end else 0
    fade_in = min(max(0, fade_in), timeline_duration)
    fade_out = min(max(0, fade_out), timeline_duration)

    return AudioSegment(
        clip_id=str(clip["id"]),
        path=str(clip["path"]),
        source_start_ms=source_start,
        source_duration_ms=source_duration,
        timeline_offset_ms=overlap_start - base_ms,
        timeline_duration_ms=timeline_duration,
        speed=speed,
        gain=gain,
        fade_in_ms=fade_in,
        fade_out_ms=fade_out,
        track_index=int(clip["track_index"]),
        denoise_enabled=bool(clip.get("denoise_enabled", False)),
        denoise_strength=float(clip.get("denoise_strength", 50.0) or 0.0),
        eq_bass_db=float(clip.get("eq_bass_db", 0.0) or 0.0),
        eq_mid_db=float(clip.get("eq_mid_db", 0.0) or 0.0),
        eq_treble_db=float(clip.get("eq_treble_db", 0.0) or 0.0),
        duck_under_dialogue=bool(clip.get("duck_under_dialogue", False)),
        duck_amount_db=float(clip.get("duck_amount_db", -12.0) if clip.get("duck_amount_db") is not None else -12.0),
    )


def audio_segments(
    state: Any,
    position_ms: int,
    fps: float,
    window_ms: int,
    track_types: Optional[Mapping[int, str]] = None,
    ffprobe_bin: str = "ffprobe",
    include_video_audio: bool = True,
    defaults: Optional[Mapping[str, Any]] = None,
) -> Tuple[List[AudioSegment], List[str]]:
    """Return the audio segments audible in ``[position_ms, +window_ms)``.

    Audio-track clips are always considered. A video-track clip's
    embedded audio is suppressed only when the same file also sits on
    an audio track (paired import, decided from the raw pre-mute state):
    including it would double the audio, and muting the audio track
    would leave it audible. A different file on an audio track (e.g.
    separate music) does not suppress the video clip's own sound — only
    the muted track goes silent. This mirrors the export path.
    """
    rate = float(fps) if fps and float(fps) > 0 else 30.0
    base = max(0, int(position_ms))
    window = max(1, int(window_ms))
    clips, warnings = normalize_preview_clips(
        state, rate, track_types, defaults
    )

    segments: List[AudioSegment] = []
    transition_fades = transition_fade_map(
        getattr(state, "transitions", ()) or ()
    )
    # Raw (pre-mute-filter) paired paths: normalized clips above already
    # excluded muted tracks, so a muted paired audio track must still
    # suppress the video clip's embedded audio — but only for the SAME
    # file. A different file on an audio track (separate music) leaves
    # the video clip's own sound audible.
    if isinstance(state, Mapping):
        raw_clips = list(state.get("clips") or ())
    else:
        raw_clips = list(getattr(state, "clips", ()) or ())
    mapped_types = dict(track_types or {})

    def _raw_track_type(item: Any) -> str:
        try:
            track = int(item.get("track_index", 0))  # type: ignore[attr-defined]
        except Exception:
            return "video"
        return str(mapped_types.get(track, "video"))

    def _norm(path: Any) -> str:
        try:
            return str(Path(str(path)).resolve()).lower()
        except Exception:
            return str(path or "").lower()

    def _raw_path(item: Any) -> Any:
        try:
            return item.get("path")  # type: ignore[attr-defined]
        except Exception:
            return getattr(item, "path", None)

    paired_audio_paths = {
        _norm(_raw_path(item))
        for item in raw_clips
        if _raw_track_type(item) == "audio" and _raw_path(item)
    }
    for clip in clips:
        track_type = clip["track_type"]
        if track_type != "audio" and not (
            track_type == "video"
            and include_video_audio
            and _norm(clip["path"]) not in paired_audio_paths
        ):
            continue
        if not _probe_has_audio(clip["path"], ffprobe_bin):
            if track_type == "audio":
                warnings.append(
                    f"Skipped audio clip '{clip['id']}': no audio stream"
                )
            continue
        fade_in_ms, fade_out_ms = transition_fades.get(clip["id"], (0, 0))
        segment = _segment_for(
            clip, base, window, fade_in_ms, fade_out_ms
        )
        if segment is not None:
            segments.append(segment)

    segments.sort(
        key=lambda item: (item.timeline_offset_ms, item.track_index, item.clip_id)
    )
    return segments, warnings


def _silence_argv(
    ffmpeg_bin: str,
    window_ms: int,
    sample_rate: int,
    channels: int,
) -> List[str]:
    window_sec = max(0.001, window_ms / 1000.0)
    return [
        str(ffmpeg_bin), "-y", "-nostdin", "-v", "error",
        "-f", "lavfi",
        "-i", f"anullsrc=r={sample_rate}:cl={_layout(channels)}",
        "-t", f"{window_sec:.3f}",
        "-f", "s16le",
        "-ac", str(channels),
        "-ar", str(sample_rate),
        "pipe:1",
    ]


def build_preview_audio_command(
    segments: Sequence[AudioSegment],
    window_ms: int,
    ffmpeg_bin: str = "ffmpeg",
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    channels: int = DEFAULT_CHANNELS,
) -> PreviewAudioCommand:
    """Build one FFmpeg command mixing *segments* into raw s16le PCM."""
    window = max(1, int(window_ms))
    rate = int(sample_rate) if sample_rate > 0 else DEFAULT_SAMPLE_RATE
    channel_count = int(channels) if channels in (1, 2) else DEFAULT_CHANNELS
    usable = list(segments)

    if not usable:
        argv = _silence_argv(ffmpeg_bin, window, rate, channel_count)
        return PreviewAudioCommand(
            argv=tuple(argv),
            sample_rate=rate,
            channels=channel_count,
            window_ms=window,
            segment_count=0,
        )

    window_sec = window / 1000.0
    argv: List[str] = [str(ffmpeg_bin), "-y", "-nostdin", "-v", "error"]
    for segment in usable:
        argv.extend(
            [
                "-ss", f"{segment.source_start_ms / 1000.0:.3f}",
                "-t", f"{segment.source_duration_ms / 1000.0:.3f}",
                "-i", segment.path,
            ]
        )

    layout = _layout(channel_count)
    parts: List[str] = []
    for index, segment in enumerate(usable):
        chain = [
            "asetpts=PTS-STARTPTS",
            f"aresample={rate}",
            f"aformat=sample_fmts=s16:channel_layouts={layout}",
        ]
        chain.extend(_atempo_chain(segment.speed))
        chain.extend(
            preview_audio_fx_filters(
                segment.denoise_enabled,
                segment.denoise_strength,
                segment.eq_bass_db,
                segment.eq_mid_db,
                segment.eq_treble_db,
            )
        )
        if abs(segment.gain - 1.0) > 1e-6:
            chain.append(f"volume={segment.gain:.6f}")
        if segment.fade_in_ms > 0:
            chain.append(
                f"afade=t=in:st=0:d={segment.fade_in_ms / 1000.0:.3f}"
            )
        if segment.fade_out_ms > 0:
            start = max(
                0.0,
                (segment.timeline_duration_ms - segment.fade_out_ms) / 1000.0,
            )
            chain.append(
                f"afade=t=out:st={start:.3f}:"
                f"d={segment.fade_out_ms / 1000.0:.3f}"
            )
        if segment.timeline_offset_ms > 0:
            delay = int(segment.timeline_offset_ms)
            chain.append(
                f"adelay={delay}|{delay}"
                if channel_count == 2
                else f"adelay={delay}"
            )
        parts.append(f"[{index}:a]{','.join(chain)}[a{index}]")

    _duck_indexes = [
        i for i, seg in enumerate(usable) if seg.duck_under_dialogue
    ]
    _dialogue_indexes = [
        i for i, seg in enumerate(usable) if not seg.duck_under_dialogue
    ]
    if _duck_indexes and _dialogue_indexes:
        if len(_dialogue_indexes) == 1:
            _dlg_src = f"a{_dialogue_indexes[0]}"
        else:
            _dlg_src = "dialogue_raw"
            parts.append(
                "".join(f"[a{i}]" for i in _dialogue_indexes)
                + f"amix=inputs={len(_dialogue_indexes)}:normalize=0:"
                f"dropout_transition=0:duration=longest[{_dlg_src}]"
            )
        parts.append(f"[{_dlg_src}]asplit=2[dialogue][duckkey]")
        _final_labels = ["dialogue"]
        for _n, _idx in enumerate(_duck_indexes):
            _out = f"ducked{_n}"
            parts.append(
                f"[a{_idx}][duckkey]"
                f"{build_duck_filter(usable[_idx].duck_amount_db)}[{_out}]"
            )
            _final_labels.append(_out)
        _mix = "".join(f"[{label}]" for label in _final_labels)
        parts.append(
            f"{_mix}amix=inputs={len(_final_labels)}:normalize=0:"
            f"dropout_transition=0:duration=longest,"
            f"atrim=0:{window_sec:.6f},apad=whole_dur={window_sec:.6f}[aout]"
        )
    else:
        mix_inputs = "".join(f"[a{index}]" for index in range(len(usable)))
        parts.append(
            f"{mix_inputs}amix=inputs={len(usable)}:normalize=0:"
            f"dropout_transition=0:duration=longest,"
            f"atrim=0:{window_sec:.6f},apad=whole_dur={window_sec:.6f}[aout]"
        )

    argv.extend(
        [
            "-filter_complex", ";".join(parts),
            "-map", "[aout]",
            "-f", "s16le",
            "-ac", str(channel_count),
            "-ar", str(rate),
            "-t", f"{window_sec:.3f}",
            "pipe:1",
        ]
    )
    return PreviewAudioCommand(
        argv=tuple(argv),
        sample_rate=rate,
        channels=channel_count,
        window_ms=window,
        segment_count=len(usable),
    )


__all__ = [
    "AudioSegment",
    "PcmStreamBuffer",
    "PreviewAudioCommand",
    "audio_segments",
    "build_preview_audio_command",
]
