"""Qt-free ffprobe helpers shared by render and preview paths."""

from __future__ import annotations

import os
import subprocess
import warnings
from functools import lru_cache
from pathlib import Path

from src.core.ffmpeg_runner import no_window_creationflags


@lru_cache(maxsize=256)
def _has_audio_cached(path: str, ffprobe_bin: str, mtime: float) -> bool:
    try:
        result = subprocess.run(
            [
                str(ffprobe_bin), "-v", "error", "-select_streams", "a",
                "-show_entries", "stream=index", "-of", "csv=p=0", path,
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
            creationflags=no_window_creationflags(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        # Do not silently drop audio: warn that the probe failed.
        warnings.warn(
            f"ffprobe audio check failed for {path!r} ({ffprobe_bin!r}): {exc}; "
            "assuming no audio.",
            RuntimeWarning,
            stacklevel=2,
        )
        return False
    if result.returncode != 0:
        # ffprobe ran but could not probe; don't silently drop audio.
        warnings.warn(
            f"ffprobe audio check failed for {path!r} (exit "
            f"{result.returncode}); assuming no audio.",
            RuntimeWarning,
            stacklevel=2,
        )
        return False
    return bool(result.stdout.strip())


def has_audio(path: str | Path, ffprobe_bin: str) -> bool:
    """Return whether a media file contains an audio stream.

    Contract: ``True`` only if an audio stream was confirmed; ``False`` if
    no audio stream OR the ffprobe probe failed. A probe failure is not
    silent — a ``RuntimeWarning`` is emitted. The answer is cached per file
    revision so a timeline with many clips only probes every file once.
    """
    target = str(path)
    try:
        mtime = os.path.getmtime(target)
    except OSError:
        mtime = 0.0
    return _has_audio_cached(target, str(ffprobe_bin), mtime)


@lru_cache(maxsize=256)
def _has_video_cached(path: str, ffprobe_bin: str, mtime: float) -> bool:
    try:
        result = subprocess.run(
            [
                str(ffprobe_bin), "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=index", "-of", "csv=p=0", path,
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
            creationflags=no_window_creationflags(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        warnings.warn(
            f"ffprobe video check failed for {path!r} ({ffprobe_bin!r}): {exc}; "
            "assuming no video.",
            RuntimeWarning,
            stacklevel=2,
        )
        return False
    if result.returncode != 0:
        warnings.warn(
            f"ffprobe video check failed for {path!r} (exit "
            f"{result.returncode}); assuming no video.",
            RuntimeWarning,
            stacklevel=2,
        )
        return False
    return bool(result.stdout.strip())


def has_video(path: str | Path, ffprobe_bin: str) -> bool:
    """Return whether a media file contains a video stream (cached)."""
    target = str(path)
    try:
        mtime = os.path.getmtime(target)
    except OSError:
        mtime = 0.0
    return _has_video_cached(target, str(ffprobe_bin), mtime)


__all__ = ["has_audio", "has_video"]
