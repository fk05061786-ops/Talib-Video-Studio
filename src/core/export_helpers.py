"""Qt-free export helpers for subtitles, chapters, and filenames.

Provides utilities to generate SRT files, FFmpeg metadata chapter files,
and clean safe output paths/filenames without any Qt dependency.
"""

from __future__ import annotations

import math
import re
import threading
from pathlib import Path
from typing import Iterable, List, Optional, Union

from src.core.markers import Marker
from src.core.render_presets import preset_output_suffix, preset_to_export_settings
from src.core.subtitles import SubtitleCue, format_srt_time


class ExportGuard:
    """Keeps only one export running at a time.

    The application exposes two export entry points (the export panel and
    the main-window toolbar). Both share this guard so a second render can
    never start while another one owns the FFmpeg processes.
    """

    def __init__(self) -> None:
        self._active = False
        self._lock = threading.RLock()

    def acquire(self) -> bool:
        """Claim the guard; return False when an export is already running."""
        with self._lock:
            if self._active:
                return False
            self._active = True
            return True

    def release(self) -> None:
        """Release the guard so another export may start."""
        with self._lock:
            self._active = False

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active


EXPORT_GUARD = ExportGuard()

_PRESET_SETTING_KEYS = (
    "video_bitrate", "audio_bitrate", "codec", "audio_codec", "crf",
    "encoder_preset", "pixel_format", "audio_only",
)


def sequence_render_geometry(
    settings: dict, sequence: dict
) -> tuple[str, float]:
    """Return ``(resolution, fps)`` for a timeline render.

    A concrete render preset defines the output resolution (a Shorts
    preset renders vertically); without a preset the timeline keeps the
    project's own resolution. Frame rate is different: the export
    panel's FPS setting always wins, because it is the control the user
    sees and edits (a preset choice mirrors itself into the panel FPS,
    and a dialog preset overwrites the panel settings wholesale, so
    both paths still reach the preset's fps through the panel value).
    The sequence fps (detected from the source clips) is only a
    fallback for programmatic callers that pass no panel fps.
    Fractional frame rates (29.97, 23.976, 59.94) are preserved;
    invalid values fall back to 30.
    """
    preset = preset_to_export_settings(str(settings.get("preset") or "")) or {}
    resolution = str(
        preset.get("resolution")
        or sequence.get("resolution")
        or settings.get("resolution")
        or "1920x1080"
    )
    fps_raw = (
        settings.get("fps")
        or preset.get("fps")
        or sequence.get("fps")
        or 30
    )
    try:
        fps = float(fps_raw)
    except (TypeError, ValueError):
        fps = 30.0
    if not math.isfinite(fps) or fps <= 0:
        fps = 30.0
    return resolution, fps


def merge_export_settings(
    panel_settings: dict, dialog_settings: dict
) -> dict:
    """Merge export-dialog settings into the export-panel settings.

    The panel owns the render controls, so the dialog only contributes the
    output path and - when a concrete preset is chosen there - that preset's
    settings. ``"custom"`` in the dialog must never erase a preset the user
    picked in the panel.
    """
    merged = dict(panel_settings)
    if dialog_settings.get("output_path") is not None:
        merged["output_path"] = dialog_settings["output_path"]
    dialog_preset = dialog_settings.get("preset")
    if dialog_preset and dialog_preset != "custom":
        merged["preset"] = dialog_preset
        # A concrete dialog preset fully redefines preset-controlled keys;
        # stale panel values must not leak through keys the preset omits.
        for key in _PRESET_SETTING_KEYS:
            merged.pop(key, None)
        preset_settings = preset_to_export_settings(str(dialog_preset)) or {}
        for key, value in preset_settings.items():
            if key != "preset":
                merged[key] = value
        for key in _PRESET_SETTING_KEYS:
            if dialog_settings.get(key) is not None:
                merged[key] = dialog_settings[key]
    suffix = preset_output_suffix(str(merged.get("preset") or ""))
    if suffix and merged.get("output_path"):
        output = Path(str(merged["output_path"]))
        if output.suffix.lower() in ("", ".mp4"):
            merged["output_path"] = output.with_suffix(suffix)
    return merged


def build_srt_document(cues: Iterable[SubtitleCue]) -> str:
    """Build a complete, properly-formatted SRT file content from subtitle cues.

    Cues are sorted by start time and numbered sequentially starting at 1.
    """
    sorted_cues = sorted(cues, key=lambda c: c.start_ms)
    blocks: List[str] = []

    for index, cue in enumerate(sorted_cues, start=1):
        start_str = format_srt_time(cue.start_ms)
        end_str = format_srt_time(cue.end_ms)
        text = cue.text.strip()
        if cue.speaker:
            text = f"{cue.speaker}: {text}"
        block = f"{index}\n{start_str} --> {end_str}\n{text}"
        blocks.append(block)

    return "\n\n".join(blocks) + ("\n" if blocks else "")


def escape_ffmetadata(val: str) -> str:
    """Escape special characters (=, ;, #, \\ and newline) for FFmpeg metadata."""
    out = str(val).replace("\\", "\\\\")
    out = out.replace("=", "\\=")
    out = out.replace(";", "\\;")
    out = out.replace("#", "\\#")
    out = out.replace("\n", "\\\n")
    return out


def build_ffmetadata_chapters(markers: Iterable[Marker]) -> str:
    """Build FFmpeg chapter metadata content from markers with duration.

    Ignores markers with 0 duration as they cannot form a valid chapter.
    """
    valid_chapters = [m for m in markers if m.duration_ms > 0]
    valid_chapters.sort(key=lambda m: m.time_ms)

    lines = [";FFMETADATA1"]
    for chapter in valid_chapters:
        lines.append("[CHAPTER]")
        lines.append("TIMEBASE=1/1000")
        lines.append(f"START={chapter.time_ms}")
        lines.append(f"END={chapter.end_ms}")
        lines.append(f"title={escape_ffmetadata(chapter.label)}")

    return "\n".join(lines) + "\n"


def sanitize_output_stem(name: str, fallback: str = "export") -> str:
    """Sanitize a filename stem by removing unsafe characters and spaces.

    Replaces invalid characters with an underscore and collapses multiple underscores.
    """
    if not name or not name.strip():
        return fallback

    # Strip unwanted chars: allow alphanumeric, dash, and underscore
    cleaned = re.sub(r"[^\w\-.]", "_", name.strip())
    # Collapse multiple underscores
    cleaned = re.sub(r"_+", "_", cleaned)
    # Strip leading/trailing dots or underscores
    cleaned = cleaned.strip("._")

    return cleaned if cleaned else fallback


def sidecar_paths(output_path: str | Path) -> tuple[Path, Path]:
    """Return ``(srt_path, ffmeta_path)`` beside a rendered video."""
    output = Path(output_path)
    stem = sanitize_output_stem(output.stem, fallback="export")
    return output.with_name(stem + ".srt"), output.with_name(stem + ".ffmeta")


def write_sidecars(
    output_path: str | Path,
    subtitle_cues: Optional[Iterable[SubtitleCue]] = None,
    chapter_markers: Optional[Iterable[Marker]] = None,
) -> List[Path]:
    """Write optional SRT/chapter sidecars; return paths actually written."""
    srt_path, ffmeta_path = sidecar_paths(output_path)
    written: List[Path] = []
    if subtitle_cues is not None:
        cues = list(subtitle_cues)
        if cues:
            srt_path.write_text(build_srt_document(cues), encoding="utf-8")
            written.append(srt_path)
    if chapter_markers is not None:
        markers = list(chapter_markers)
        if markers:
            ffmeta_path.write_text(
                build_ffmetadata_chapters(markers), encoding="utf-8"
            )
            written.append(ffmeta_path)
    return written


__all__ = [
    "EXPORT_GUARD",
    "ExportGuard",
    "build_ffmetadata_chapters",
    "build_srt_document",
    "escape_ffmetadata",
    "merge_export_settings",
    "sanitize_output_stem",
    "sequence_render_geometry",
    "sidecar_paths",
    "write_sidecars",
]
