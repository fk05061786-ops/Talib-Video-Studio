"""Media processing utilities for Talib Video Studio.

Provides video duration inspection, frame extraction, and thumbnail generation
using FFmpeg/ffprobe.
"""

from __future__ import annotations

import os
import subprocess
import json
from collections import OrderedDict
from pathlib import Path
from typing import TYPE_CHECKING, Optional, Dict, Any

if TYPE_CHECKING:
    # Type-only: the Qt imports stay lazy (inside get_clip_thumbnail)
    # so this core module remains importable without PySide6.
    from PySide6.QtGui import QPixmap

from src.utils.packaging import resolve_binary
from src.core.ffmpeg_runner import no_window_creationflags
from src.core.media_cache import MediaAssetCache

# Bounded LRU of generated thumbnail pixmaps (oldest evicted first).
_THUMBNAIL_CACHE_MAX = 64
_thumbnail_pixmaps: "OrderedDict[tuple, QPixmap]" = OrderedDict()


def _remember_thumbnail(key: tuple, pixmap: "QPixmap") -> None:
    """Store a thumbnail pixmap, evicting least-recently-used entries."""
    _thumbnail_pixmaps[key] = pixmap
    _thumbnail_pixmaps.move_to_end(key)
    while len(_thumbnail_pixmaps) > _THUMBNAIL_CACHE_MAX:
        _thumbnail_pixmaps.popitem(last=False)


# Bounded LRU of ffprobe results keyed by (path, mtime_ns, size) so a
# replaced file never serves a stale entry. Importing one file used to
# probe it up to three times on the UI thread (player, source monitor,
# window); the cache collapses that to a single ffprobe run.
_MEDIA_INFO_CACHE_MAX = 128
_media_info_cache: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()


def _media_info_cache_key(path_obj: Path) -> Optional[tuple]:
    try:
        stat = path_obj.stat()
    except OSError:
        return None
    return (str(path_obj), stat.st_mtime_ns, stat.st_size)


def get_media_info(path: str | Path) -> Dict[str, Any]:
    """Inspect media file using ffprobe and return metadata dict."""
    path_obj = Path(path)
    path_str = str(path_obj)
    cache_key = _media_info_cache_key(path_obj)
    if cache_key is not None and cache_key in _media_info_cache:
        _media_info_cache.move_to_end(cache_key)
        return dict(_media_info_cache[cache_key])
    info = {
        "duration": 0.0,
        "resolution": "1920x1080",
        "fps": 30.0,
        "format": path_obj.suffix.lstrip(".").lower(),
        "size": path_obj.stat().st_size if path_obj.exists() else 0,
    }

    if not path_obj.is_file():
        return info
    ffprobe_bin = resolve_binary("ffprobe") or os.environ.get(
        "FFPROBE_PATH", "ffprobe"
    )
    try:
        cmd = [
            ffprobe_bin,
            "-v", "quiet",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            path_str,
        ]
        result = subprocess.run(
            cmd, capture_output=True, text=True, check=True, timeout=15,
            creationflags=no_window_creationflags(),
        )
        data = json.loads(result.stdout)

        # Duration from format
        if "format" in data and "duration" in data["format"]:
            info["duration"] = float(data["format"]["duration"])

        # Video stream details
        for stream in data.get("streams", []):
            if stream.get("codec_type") == "video":
                w = stream.get("width", 1920)
                h = stream.get("height", 1080)
                info["resolution"] = f"{w}x{h}"

                # Parse FPS from r_frame_rate (e.g. "30/1" or "30000/1001")
                r_fps = stream.get("r_frame_rate", "30/1")
                if "/" in r_fps:
                    num, den = r_fps.split("/")
                    if float(den) > 0:
                        info["fps"] = float(num) / float(den)
                break
    except Exception:
        # Fallback defaults if ffprobe is unavailable or fails
        pass

    if cache_key is not None and info.get("duration", 0) > 0:
        _media_info_cache[cache_key] = dict(info)
        _media_info_cache.move_to_end(cache_key)
        while len(_media_info_cache) > _MEDIA_INFO_CACHE_MAX:
            _media_info_cache.popitem(last=False)
    return info


def get_media_duration(path: str | Path) -> float:
    """Return media duration in seconds."""
    return get_media_info(path)["duration"]


def extract_frame(path: str | Path, time_sec: float, output_path: str | Path) -> bool:
    """Extract a single video frame at *time_sec* to *output_path*."""
    ffmpeg_bin = resolve_binary("ffmpeg") or os.environ.get(
        "FFMPEG_PATH", "ffmpeg"
    )
    try:
        cmd = [
            ffmpeg_bin,
            "-y",
            "-ss", f"{time_sec:.3f}",
            "-i", str(path),
            "-vframes", "1",
            str(output_path),
        ]
        subprocess.run(
            cmd, capture_output=True, check=True,
            creationflags=no_window_creationflags(),
        )
        return True
    except Exception:
        return False


def get_clip_thumbnail(path: str | Path, width: int = 160, height: int = 90) -> QPixmap:
    """Generate or load a real thumbnail QPixmap for the given media file.

    This is the module's only GUI-bound helper, so PySide6 is imported
    lazily here rather than at module level.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap
    key = (str(path), int(width), int(height))
    cached = _thumbnail_pixmaps.get(key)
    if cached is not None and not cached.isNull():
        _thumbnail_pixmaps.move_to_end(key)
        return cached
    fallback = QPixmap(max(1, width), max(1, height))
    # QPixmap.fill() takes a color, not a QImage.Format (the old
    # Format_RGB32 argument raised TypeError on the cache-miss path).
    fallback.fill(Qt.black)
    try:
        cache = MediaAssetCache()
        images = cache.thumbnails(path, count=1, width=width, height=height)
        if images:
            pixmap = QPixmap(str(images[0]))
            if not pixmap.isNull():
                result = pixmap.scaled(
                    max(1, width), max(1, height),
                    Qt.KeepAspectRatio, Qt.SmoothTransformation,
                )
                _remember_thumbnail(key, result)
                return result
    except Exception:
        pass
    return fallback