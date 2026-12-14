"""FFmpeg export utilities for Talib Video Studio.

Provides a thin wrapper around the ``ffmpeg`` CLI to export video files
with optional trimming, resolution scaling, effects, and frame‑rate conversion.
The heavy work runs in a ``QThread`` so the GUI stays responsive.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Callable, List, Optional, Any, Dict, Tuple

from PySide6.QtCore import QThread, Signal

from src.core.text_styles import (
    TextStyle,
    build_drawtext,
    strip_fontweight,
    style_from_dict,
)
from src.core.sequence_renderer import _atempo_filters
from src.core.grading import (
    build_grade_filter,
    build_lut_filter,
    merge_grade,
    normalize_grade,
)
from src.core.chroma import build_chroma_filter
from src.core.audio_mixer import (
    build_audio_filter,
    build_loudness_filter,
    normalize_audio_settings,
)
from src.core.export_helpers import write_sidecars
from src.core.export_validation import validate_export_request
from src.core.ffmpeg_capabilities import (
    CRF_CODECS,
    H264_HW_ENCODERS,
    encoder_quality_args,
    resolve_encoder,
)
from src.core.ffmpeg_runner import (  # noqa: F401 - re-exported for callers
    format_elapsed,
    format_progress_status,
    parse_ffmpeg_duration,
    parse_ffmpeg_progress,
    run_ffmpeg,
)
from src.core.render_presets import preset_to_export_settings
from src.utils.packaging import resolve_binary



_EXPORT_KEYS = (
    "resolution", "fps", "start_sec", "duration_sec", "speed", "volume",
    "fade_in", "fade_out", "brightness", "contrast", "saturation", "opacity",
    "scale", "text_overlay", "text_style", "grade", "chroma", "audio_mix",
    "lut_path",
    "loudnorm", "subtitle_cues", "chapter_markers", "encoder_preset",
    "video_bitrate", "audio_bitrate", "codec", "audio_codec", "crf",
    "pixel_format", "audio_only",
)

_PRESET_KEYS = (
    "video_bitrate", "audio_bitrate", "codec", "audio_codec", "crf",
    "encoder_preset", "pixel_format", "audio_only",
)


def export_kwargs(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Map an export settings dict to ``FFmpegExporter.export_video`` kwargs."""
    kwargs = {key: settings[key] for key in _EXPORT_KEYS if key in settings}
    preset = preset_to_export_settings(settings.get("preset")) if settings.get(
        "preset"
    ) else None
    if preset is not None:
        for key in _PRESET_KEYS:
            if key not in preset:
                continue
            value = settings.get(key)
            if value is None or value == "":
                value = preset[key]
            if key == "codec" and value == "auto":
                # W4: Auto defers to the preset's codec (e.g. HEVC
                # presets stay HEVC); without a preset codec it resolves
                # to the best verified GPU encoder downstream.
                value = preset[key]
            kwargs[key] = value
    kwargs.setdefault("resolution", "1920x1080")
    kwargs.setdefault("fps", 30)
    return kwargs


def _num(value: Any, default: float) -> float:
    """Coerce to a finite float, returning *default* for invalid/NaN/inf."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    if result != result or result in (float("inf"), float("-inf")):
        return default
    return result


class FFmpegExporter:
    """Utility class that builds and runs an FFmpeg command.

    Parameters
    ----------
    ffmpeg_bin: str, optional
        Path to the ``ffmpeg`` executable. Defaults to ``"ffmpeg"`` which
        relies on the binary being in ``PATH``.
    """

    def __init__(
        self,
        ffmpeg_bin: str = "ffmpeg",
        config: Optional[Dict[str, str]] = None,
    ) -> None:
        if str(ffmpeg_bin) in ("ffmpeg", "ffmpeg.exe"):
            self.ffmpeg_bin = resolve_binary("ffmpeg", config) or str(ffmpeg_bin)
        else:
            self.ffmpeg_bin = str(ffmpeg_bin)

    # ------------------------------------------------------------------
    # Command builder
    # ------------------------------------------------------------------
    def build_command(
        self,
        input_path: Path,
        output_path: Path,
        resolution: str = "1920x1080",
        fps: int = 30,
        start_sec: Optional[float] = None,
        duration_sec: Optional[float] = None,
        speed: float = 1.0,
        volume: float = 1.0,
        fade_in: float = 0.0,
        fade_out: float = 0.0,
        brightness: float = 0.0,
        contrast: float = 1.0,
        saturation: float = 1.0,
        opacity: float = 1.0,
        scale: float = 1.0,
        text_overlay: Optional[str] = None,
        text_style: Optional[Any] = None,
        grade: Optional[Any] = None,
        chroma: Optional[Any] = None,
        lut_path: Optional[Any] = None,
        audio_mix: Optional[Any] = None,
        loudnorm: bool = False,
        encoder_preset: Optional[str] = None,
        video_bitrate: Optional[str] = None,
        audio_bitrate: Optional[str] = None,
        codec: Optional[str] = None,
        audio_codec: Optional[str] = None,
        crf: Optional[int] = None,
        pixel_format: Optional[str] = None,
        audio_only: bool = False,
    ) -> List[str]:
        """Construct the FFmpeg CLI argument list."""
        try:
            target_w, target_h = map(int, resolution.lower().split("x"))
        except Exception:
            raise ValueError(f"Invalid resolution '{resolution}'")

        # Reject non-finite numeric settings; fall back to safe defaults.
        fps = _num(fps, 30)
        speed = _num(speed, 1.0)
        volume = _num(volume, 1.0)
        brightness = _num(brightness, 0.0)
        contrast = _num(contrast, 1.0)
        saturation = _num(saturation, 1.0)
        opacity = _num(opacity, 1.0)
        scale = _num(scale, 1.0)
        fade_in = max(0.0, _num(fade_in, 0.0))
        fade_out = max(0.0, _num(fade_out, 0.0))
        if start_sec is not None:
            start_sec = _num(start_sec, 0.0)
        if duration_sec is not None:
            duration_sec = _num(duration_sec, 0.0)
        if not math.isfinite(fps) or fps <= 0:
            fps = 30.0
        if speed <= 0:
            speed = 1.0

        # Video filters
        v_filters = []
        # Audio filters
        a_filters = []

        if speed != 1.0 and speed > 0:
            v_filters.append(f"setpts={1/speed}*PTS")
            a_filters.extend(_atempo_filters(speed))

        if audio_mix is not None:
            mix_filter = build_audio_filter(
                normalize_audio_settings(audio_mix),
                int(duration_sec * 1000) if duration_sec else None,
            )
            if mix_filter:
                a_filters.append(mix_filter)
        elif volume != 1.0:
            a_filters.append(f"volume={volume}")
        if loudnorm:
            a_filters.append(build_loudness_filter())

        # Chroma key and color grading (legacy brightness/contrast/saturation
        # remain supported and override the matching grading fields).
        chroma_filter = build_chroma_filter(chroma)
        if chroma_filter:
            v_filters.append(chroma_filter)

        if grade is not None:
            grade_settings = normalize_grade(grade)
            if brightness != 0.0 or contrast != 1.0 or saturation != 1.0:
                grade_settings = merge_grade(
                    grade_settings,
                    {
                        "brightness": brightness,
                        "contrast": contrast,
                        "saturation": saturation,
                    },
                )
        else:
            grade_settings = normalize_grade(
                {
                    "brightness": brightness,
                    "contrast": contrast,
                    "saturation": saturation,
                }
            )
        grade_filter = build_grade_filter(grade_settings)
        if grade_filter:
            v_filters.append(grade_filter)
        lut_filter = build_lut_filter(lut_path)
        if lut_filter:
            v_filters.append(lut_filter)

        if opacity < 1.0:
            v_filters.append(f"format=rgba,colorchannelmixer=aa={opacity}")

        if scale != 1.0:
            v_filters.append(f"scale=iw*{scale}:ih*{scale}")

        if fade_in > 0:
            v_filters.append(f"fade=in:0:{int(fade_in*fps)}")
        if fade_out > 0 and duration_sec:
            v_filters.append(f"fade=out:{int(duration_sec*fps - fade_out*fps)}:{int(fade_out*fps)}")

        if text_style is not None:
            style = (
                style_from_dict(text_style)
                if isinstance(text_style, dict)
                else text_style
            )
            if isinstance(style, TextStyle) and style.text:
                # FFmpeg drawtext does not accept fontweight; keep the style
                # metadata but strip it from the executable filter chain.
                drawtext = strip_fontweight(build_drawtext(style))
                v_filters.append(drawtext)
        elif text_overlay:
            v_filters.append(
                strip_fontweight(build_drawtext(TextStyle(text=text_overlay)))
            )

        # Final Scale/Pad to target resolution
        v_filters.append(f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease")
        v_filters.append(f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2")

        vf = ",".join(v_filters)
        af = ",".join(a_filters)

        cmd: List[str] = [self.ffmpeg_bin, "-y"]
        if start_sec is not None:
            cmd.extend(["-ss", f"{start_sec:.3f}"])
        cmd.extend(["-i", str(input_path)])
        if duration_sec is not None:
            cmd.extend(["-t", f"{duration_sec:.3f}"])

        if audio_only:
            cmd.append("-vn")
            if a_filters:
                cmd.extend(["-af", af])
            cmd.extend([
                "-c:a", audio_codec or "aac", "-b:a", audio_bitrate or "128k",
                str(output_path),
            ])
            return cmd

        cmd.extend(["-vf", vf])
        if a_filters:
            cmd.extend(["-af", af])

        video_codec = codec or "libx264"
        cmd.extend(["-r", str(fps), "-c:v", video_codec])
        if video_codec in H264_HW_ENCODERS:
            # W4: GPU hardware encoders take their own quality flags.
            cmd.extend(
                encoder_quality_args(
                    video_codec,
                    bitrate=video_bitrate,
                    crf=crf,
                    preset=encoder_preset,
                )
            )
        elif encoder_preset and video_codec in ("libx264", "libx265"):
            cmd.extend(["-preset", encoder_preset])
            if video_bitrate:
                cmd.extend(["-b:v", video_bitrate])
            elif crf is not None and video_codec in CRF_CODECS:
                cmd.extend(["-crf", str(int(crf))])
            elif video_codec in CRF_CODECS:
                cmd.extend(["-crf", "23"])
        elif video_bitrate:
            cmd.extend(["-b:v", video_bitrate])
        elif crf is not None and video_codec in CRF_CODECS:
            cmd.extend(["-crf", str(int(crf))])
        elif video_codec in CRF_CODECS:
            cmd.extend(["-crf", "23"])
        # Non-CRF codecs (e.g. prores_ks, dnxhd) get no H.264/H.265 -crf.
        cmd.extend([
            "-pix_fmt", pixel_format or "yuv420p",
            "-c:a", audio_codec or "aac", "-b:a", audio_bitrate or "128k",
        ])
        if Path(str(output_path)).suffix.lower() in (".mp4", ".mov", ".m4v"):
            cmd.extend(["-movflags", "+faststart"])
        cmd.append(str(output_path))
        return cmd

    def build_concat_command(
        self,
        clips: List[Dict[str, Any]],
        output_path: Path,
        resolution: str = "1920x1080",
        fps: int = 30,
        muted_tracks: Optional[List[int]] = None,
        transitions: Optional[List[Dict[str, Any]]] = None,
    ) -> List[str]:
        """Build a concat (or crossfade) command, skipping muted tracks.

        Legacy playlist-style clips (``path`` plus optional ``start_sec``
        / ``duration_sec`` source trims) are laid out back-to-back on
        the timeline and rendered through the active sequence pipeline
        (:func:`src.core.sequence_renderer.build_sequence_command`), so
        format/fps normalization, silent-audio padding and per-clip
        grade/chroma/LUT/text apply. Kept for API compatibility; the
        app's own exports use ``SequenceRenderer`` directly.

        Clips without ``duration_sec`` are probed with ffprobe; clips
        whose files are missing or unprobeable are skipped, and a
        ``ValueError`` is raised when nothing usable remains.
        ``transitions[i]`` crossfades clip *i* into clip *i+1* (after
        muted tracks are removed).
        """
        from src.core.media import get_media_info
        from src.core.media_probe import has_audio
        from src.core.sequence_renderer import (
            build_sequence_command,
            normalize_clips,
        )

        muted = set()
        for track in muted_tracks or []:
            try:
                muted.add(int(track))
            except (TypeError, ValueError):
                continue

        converted: List[Dict[str, Any]] = []
        cursor_ms = 0
        previous_start_ms = 0
        previous_duration_ms = 0
        for clip in clips:
            try:
                track = int(clip.get("track_index", 0) or 0)
            except (TypeError, ValueError):
                track = 0
            if track in muted:
                continue
            try:
                speed = float(clip.get("speed", 1.0) or 1.0)
            except (TypeError, ValueError):
                speed = 1.0
            if speed <= 0:
                speed = 1.0
            in_ms = max(
                0, int(round(float(clip.get("start_sec") or 0) * 1000))
            )
            duration_sec = clip.get("duration_sec")
            if duration_sec is None:
                duration_sec = float(
                    get_media_info(clip.get("path", "")).get("duration") or 0
                )
            src_ms = max(0, int(round(float(duration_sec or 0) * 1000)))

            item = dict(clip)
            item.setdefault("id", f"clip_{len(converted)}")
            item["in_point_ms"] = in_ms
            if src_ms > 0:
                item["out_point_ms"] = in_ms + src_ms
                item["duration_ms"] = int(round(src_ms / speed))
            else:
                item.pop("out_point_ms", None)
                item.pop("duration_ms", None)

            if converted and transitions:
                index = len(converted) - 1
                if index < len(transitions):
                    overlap = int(transitions[index].get("duration_ms", 0) or 0)
                    overlap = max(0, min(overlap, previous_duration_ms))
                    cursor_ms = max(previous_start_ms, cursor_ms - overlap)
            item["start_ms"] = cursor_ms
            previous_start_ms = cursor_ms
            previous_duration_ms = item.get("duration_ms", 0)
            cursor_ms += previous_duration_ms
            converted.append(item)

        synth_transitions = []
        for index in range(len(converted) - 1):
            if not transitions or index >= len(transitions):
                break
            transition = transitions[index]
            synth_transitions.append(
                {
                    "from_id": converted[index]["id"],
                    "to_id": converted[index + 1]["id"],
                    "kind": transition.get("kind", "crossfade"),
                    "duration_ms": int(transition.get("duration_ms", 0) or 0),
                }
            )

        usable, _warnings = normalize_clips(
            converted, transitions=synth_transitions or None
        )
        if not usable:
            raise ValueError(
                "No active clips to export (all tracks may be muted)"
            )
        ffprobe_bin = resolve_binary("ffprobe") or "ffprobe"
        audio_clips = {
            clip.id: has_audio(clip.path, ffprobe_bin) for clip in usable
        }
        cmd, _duration = build_sequence_command(
            usable,
            output_path,
            fps=fps,
            resolution=resolution,
            ffmpeg_bin=self.ffmpeg_bin,
            ffprobe_bin=ffprobe_bin,
            audio_clips=audio_clips,
        )
        return cmd

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------
    def export_video(
        self,
        input_path: Path,
        output_path: Path,
        resolution: str = "1920x1080",
        fps: int = 30,
        start_sec: Optional[float] = None,
        duration_sec: Optional[float] = None,
        speed: float = 1.0,
        volume: float = 1.0,
        fade_in: float = 0.0,
        fade_out: float = 0.0,
        brightness: float = 0.0,
        contrast: float = 1.0,
        saturation: float = 1.0,
        opacity: float = 1.0,
        scale: float = 1.0,
        text_overlay: Optional[str] = None,
        text_style: Optional[Any] = None,
        grade: Optional[Any] = None,
        chroma: Optional[Any] = None,
        lut_path: Optional[Any] = None,
        audio_mix: Optional[Any] = None,
        loudnorm: bool = False,
        subtitle_cues: Optional[Any] = None,
        chapter_markers: Optional[Any] = None,
        encoder_preset: Optional[str] = None,
        video_bitrate: Optional[str] = None,
        audio_bitrate: Optional[str] = None,
        codec: Optional[str] = None,
        audio_codec: Optional[str] = None,
        crf: Optional[int] = None,
        pixel_format: Optional[str] = None,
        audio_only: bool = False,
        on_progress: Optional[Callable[[int, str], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> Tuple[bool, str]:
        """Run FFmpeg to export the video, optionally reporting progress."""
        output_path = Path(output_path)
        error = validate_export_request(input_path, output_path, self.ffmpeg_bin)
        if error is not None:
            return False, error
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            return False, f"Failed to create output directory: {exc}"

        codec, encoder_note = resolve_encoder(self.ffmpeg_bin, codec)
        cmd = self.build_command(
            input_path,
            output_path,
            resolution=resolution,
            fps=fps,
            start_sec=start_sec,
            duration_sec=duration_sec,
            speed=speed,
            volume=volume,
            fade_in=fade_in,
            fade_out=fade_out,
            brightness=brightness,
            contrast=contrast,
            saturation=saturation,
            opacity=opacity,
            scale=scale,
            text_overlay=text_overlay,
            text_style=text_style,
            grade=grade,
            chroma=chroma,
            lut_path=lut_path,
            audio_mix=audio_mix,
            loudnorm=loudnorm,
            encoder_preset=encoder_preset,
            video_bitrate=video_bitrate,
            audio_bitrate=audio_bitrate,
            codec=codec,
            audio_codec=audio_codec,
            crf=crf,
            pixel_format=pixel_format,
            audio_only=audio_only,
        )

        def report(progress) -> None:
            if on_progress is None:
                return
            on_progress(progress.percent, format_progress_status(progress))

        result = run_ffmpeg(
            cmd,
            output_path,
            total_sec=duration_sec or 0.0,
            on_progress=report,
            should_cancel=should_cancel,
            success_message="Export completed successfully.",
        )
        fallback_note = ""
        if not result.ok:
            # W4 runtime fallback: retry once with libx264 when a GPU
            # encoder fails mid-export so the user still gets their file.
            cancelled = bool(should_cancel is not None and should_cancel())
            if codec in H264_HW_ENCODERS and not cancelled:
                retry_cmd = self.build_command(
                    input_path,
                    output_path,
                    resolution=resolution,
                    fps=fps,
                    start_sec=start_sec,
                    duration_sec=duration_sec,
                    speed=speed,
                    volume=volume,
                    fade_in=fade_in,
                    fade_out=fade_out,
                    brightness=brightness,
                    contrast=contrast,
                    saturation=saturation,
                    opacity=opacity,
                    scale=scale,
                    text_overlay=text_overlay,
                    text_style=text_style,
                    grade=grade,
                    chroma=chroma,
                    lut_path=lut_path,
                    audio_mix=audio_mix,
                    loudnorm=loudnorm,
                    encoder_preset=encoder_preset,
                    video_bitrate=video_bitrate,
                    audio_bitrate=audio_bitrate,
                    codec="libx264",
                    audio_codec=audio_codec,
                    crf=crf,
                    pixel_format=pixel_format,
                    audio_only=audio_only,
                )
                retry_result = run_ffmpeg(
                    retry_cmd,
                    output_path,
                    total_sec=duration_sec or 0.0,
                    on_progress=report,
                    should_cancel=should_cancel,
                    success_message="Export completed successfully.",
                )
                if not retry_result.ok:
                    return False, retry_result.message
                result = retry_result
                fallback_note = (
                    f" Hardware encoder {codec} failed during export;"
                    " automatically retried with libx264 (CPU)."
                )
            else:
                return False, result.message

        message = result.message + fallback_note
        if encoder_note:
            message += " " + encoder_note
        try:
            sidecars = write_sidecars(
                output_path, subtitle_cues, chapter_markers
            )
        except OSError as exc:
            return False, f"Export rendered but sidecar write failed: {exc}"
        if sidecars:
            message += " Sidecars: " + ", ".join(path.name for path in sidecars)
        message += f" Elapsed {format_elapsed(result.elapsed)}."
        return True, message


class ExportWorkerThread(QThread):
    """Runs FFmpeg export in a background thread."""

    finished_export = Signal(bool, str, bool)
    progress = Signal(int)
    status = Signal(str)

    def __init__(
        self,
        exporter: FFmpegExporter,
        input_path: Path,
        output_path: Path,
        resolution: str = "1920x1080",
        fps: int = 30,
        start_sec: Optional[float] = None,
        duration_sec: Optional[float] = None,
        speed: float = 1.0,
        volume: float = 1.0,
        fade_in: float = 0.0,
        fade_out: float = 0.0,
        brightness: float = 0.0,
        contrast: float = 1.0,
        saturation: float = 1.0,
        opacity: float = 1.0,
        scale: float = 1.0,
        text_overlay: Optional[str] = None,
        text_style: Optional[Any] = None,
        grade: Optional[Any] = None,
        chroma: Optional[Any] = None,
        audio_mix: Optional[Any] = None,
        loudnorm: bool = False,
        subtitle_cues: Optional[Any] = None,
        chapter_markers: Optional[Any] = None,
        options: Optional[Dict[str, Any]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.options = dict(options or {})
        self._cancelled = False
        self.exporter = exporter
        self.input_path = input_path
        self.output_path = output_path
        self.resolution = resolution
        self.fps = fps
        self.start_sec = start_sec
        self.duration_sec = duration_sec
        self.speed = speed
        self.volume = volume
        self.fade_in = fade_in
        self.fade_out = fade_out
        self.brightness = brightness
        self.contrast = contrast
        self.saturation = saturation
        self.opacity = opacity
        self.scale = scale
        self.text_overlay = text_overlay
        self.text_style = text_style
        self.grade = grade
        self.chroma = chroma
        self.audio_mix = audio_mix
        self.loudnorm = loudnorm
        self.subtitle_cues = subtitle_cues
        self.chapter_markers = chapter_markers

    def cancel(self) -> None:
        """Request cooperative cancellation of the running FFmpeg process."""
        self._cancelled = True
        self.status.emit("Cancelling export...")

    def run(self) -> None:
        params: Dict[str, Any] = {
            "resolution": self.resolution,
            "fps": self.fps,
            "start_sec": self.start_sec,
            "duration_sec": self.duration_sec,
            "speed": self.speed,
            "volume": self.volume,
            "fade_in": self.fade_in,
            "fade_out": self.fade_out,
            "brightness": self.brightness,
            "contrast": self.contrast,
            "saturation": self.saturation,
            "opacity": self.opacity,
            "scale": self.scale,
            "text_overlay": self.text_overlay,
            "text_style": self.text_style,
            "grade": self.grade,
            "chroma": self.chroma,
            "audio_mix": self.audio_mix,
            "loudnorm": self.loudnorm,
            "subtitle_cues": self.subtitle_cues,
            "chapter_markers": self.chapter_markers,
        }
        params.update(self.options)

        def on_progress(percent: int, status: str) -> None:
            self.progress.emit(percent)
            self.status.emit(status[-160:])

        try:
            success, message = self.exporter.export_video(
                self.input_path,
                self.output_path,
                on_progress=on_progress,
                should_cancel=lambda: self._cancelled,
                **params,
            )
        except Exception as exc:  # never let a worker die silently
            success, message = False, f"Unexpected export error: {exc}"
        cancelled = (
            not success and self._cancelled and "cancel" in str(message).lower()
        )
        self.finished_export.emit(success, message, cancelled)

class SequenceRenderWorker(QThread):
    """Render a whole timeline in the background without blocking the GUI."""

    finished_export = Signal(bool, str, bool)
    progress = Signal(int)
    status = Signal(str)

    def __init__(
        self,
        renderer: Any,
        clips: List[Dict[str, Any]],
        output: Path,
        fps: float = 30,
        resolution: str = "1920x1080",
        transitions: Optional[List[Dict[str, Any]]] = None,
        muted_tracks: Optional[List[int]] = None,
        defaults: Optional[Dict[str, Any]] = None,
        track_types: Optional[Dict[int, str]] = None,
        options: Optional[Dict[str, Any]] = None,
        parent=None,
        solo_tracks: Optional[List[int]] = None,
        range_in_ms: Optional[int] = None,
        range_out_ms: Optional[int] = None,
        hidden_tracks: Optional[List[int]] = None,
    ) -> None:
        super().__init__(parent)
        self.renderer = renderer
        self.clips = clips
        self.output = output
        self.fps = fps
        self.resolution = resolution
        self.transitions = transitions or []
        self.muted_tracks = muted_tracks or []
        self.hidden_tracks = hidden_tracks or []
        self.solo_tracks = solo_tracks or []
        self.defaults = defaults or {}
        self.track_types = track_types or {}
        self.options = options or {}
        self.range_in_ms = range_in_ms
        self.range_out_ms = range_out_ms
        self._cancelled = False

    def cancel(self) -> None:
        """Request cooperative cancellation of the sequence render."""
        self._cancelled = True
        self.status.emit("Cancelling sequence render...")

    def run(self) -> None:
        def on_progress(percent: int, status: str) -> None:
            self.progress.emit(percent)
            self.status.emit(status[-160:])

        try:
            success, message = self.renderer.render(
                self.clips,
                self.output,
                fps=self.fps,
                resolution=self.resolution,
                transitions=self.transitions,
                muted_tracks=self.muted_tracks,
                hidden_tracks=self.hidden_tracks,
                solo_tracks=self.solo_tracks,
                defaults=self.defaults,
                track_types=self.track_types,
                options=self.options,
                on_progress=on_progress,
                should_cancel=lambda: self._cancelled,
                range_in_ms=self.range_in_ms,
                range_out_ms=self.range_out_ms,
            )
        except Exception as exc:  # never leave the GUI waiting on a dead worker
            success, message = False, f"Unexpected sequence render error: {exc}"
        cancelled = (
            not success and self._cancelled and "cancel" in str(message).lower()
        )
        self.finished_export.emit(success, message, cancelled)
