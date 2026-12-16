"""Cached media assets for timeline clipping (Qt-free).

Thumbnails and waveform peaks are derived from the real source media with
FFmpeg, cached on disk by content identity, and reused by the Qt timeline.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional

from src.core.audio import extract_waveform_peaks
from src.core.ffmpeg_runner import no_window_creationflags
from src.utils.packaging import resolve_binary, user_cache_dir

# Per-user cache under %LOCALAPPDATA%\TalibVideoStudio\cache: writable even
# when the frozen EXE runs from read-only C:\Program Files.
CACHE_DIR = user_cache_dir()

# Disk-cache bounds: oldest entries are pruned once a cache grows past
# these counts (entries are regenerable, so eviction is always safe).
MAX_THUMB_DIRS = 256
MAX_WAVEFORM_FILES = 512


def cache_key(*parts: object) -> str:
    """Return a stable short key for media path + extraction parameters."""
    digest = hashlib.sha256("|".join(str(part) for part in parts).encode("utf-8"))
    return digest.hexdigest()[:20]


def probe_duration(path: str | Path, ffprobe_bin: Optional[str] = None) -> float:
    """Return media duration in seconds via ffprobe, or ``0.0`` on failure."""
    binary = ffprobe_bin or resolve_binary("ffprobe") or "ffprobe"
    try:
        result = subprocess.run(
            [
                str(binary), "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
            creationflags=no_window_creationflags(),
        )
        return max(0.0, float(result.stdout.strip())) if result.returncode == 0 else 0.0
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0.0


class MediaAssetCache:
    """Generate and cache thumbnails/waveforms for timeline clips."""

    def __init__(
        self,
        folder: Optional[str | Path] = None,
        ffmpeg_bin: Optional[str] = None,
        ffprobe_bin: Optional[str] = None,
    ) -> None:
        self.folder = Path(folder) if folder else CACHE_DIR
        self.ffmpeg_bin = ffmpeg_bin or resolve_binary("ffmpeg") or "ffmpeg"
        self.ffprobe_bin = ffprobe_bin or resolve_binary("ffprobe") or "ffprobe"

    def prune(
        self,
        max_thumbs: int = MAX_THUMB_DIRS,
        max_waveforms: int = MAX_WAVEFORM_FILES,
    ) -> int:
        """Delete oldest cache entries beyond the configured bounds.

        Returns the number of removed entries. Pruning only ever removes
        regenerable cache data; failures are ignored.
        """
        removed = 0
        thumbs_dir = self.folder / "thumbs"
        if thumbs_dir.is_dir():
            entries = sorted(
                (d for d in thumbs_dir.iterdir() if d.is_dir()),
                key=lambda d: d.stat().st_mtime,
            )
            for entry in entries[: max(0, len(entries) - max_thumbs)]:
                try:
                    shutil.rmtree(entry, ignore_errors=True)
                    removed += 1
                except OSError:
                    pass
        waveforms_dir = self.folder / "waveforms"
        if waveforms_dir.is_dir():
            files = sorted(
                (f for f in waveforms_dir.iterdir() if f.is_file()),
                key=lambda f: f.stat().st_mtime,
            )
            for entry in files[: max(0, len(files) - max_waveforms)]:
                try:
                    entry.unlink()
                    removed += 1
                except OSError:
                    pass
        return removed

    def thumbnails(
        self,
        path: str | Path,
        count: int = 3,
        width: int = 128,
        height: int = 72,
    ) -> List[Path]:
        """Return cached JPEG thumbnails sampled across the source clip."""
        source = Path(path)
        count = max(1, int(count))
        if not source.is_file() or count > 64:
            return []
        try:
            stat = source.stat()
        except OSError:
            return []
        key = cache_key(
            str(source.resolve()), stat.st_mtime_ns, stat.st_size,
            count, width, height,
        )
        directory = self.folder / "thumbs" / key
        expected = [directory / f"{index:02d}.jpg" for index in range(count)]
        if all(item.is_file() and item.stat().st_size > 0 for item in expected):
            return expected
        duration = probe_duration(source, self.ffprobe_bin)
        if duration <= 0:
            return []
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            return []
        created: List[Path] = []
        for index, target in enumerate(expected):
            timestamp = duration * (index + 0.5) / count
            command = [
                str(self.ffmpeg_bin), "-y", "-ss", f"{timestamp:.3f}",
                "-i", str(source), "-frames:v", "1",
                "-vf", f"scale={max(2, width)}:{max(2, height)}",
                "-q:v", "5", str(target),
            ]
            try:
                result = subprocess.run(
                    command, capture_output=True, timeout=30, check=False,
                    creationflags=no_window_creationflags(),
                )
            except (OSError, subprocess.TimeoutExpired):
                break
            if result.returncode != 0 or not target.is_file():
                break
            created.append(target)
        if len(created) == count:
            self.prune()
            return created
        return []

    def waveform(
        self,
        path: str | Path,
        bucket_count: int = 160,
        start_sec: float = 0.0,
        duration_sec: Optional[float] = None,
    ) -> List[float]:
        """Return cached normalized waveform peaks for a source clip."""
        source = Path(path)
        bucket_count = max(1, int(bucket_count))
        if not source.is_file():
            return []
        try:
            stat = source.stat()
        except OSError:
            return []
        key = cache_key(
            str(source.resolve()), stat.st_mtime_ns, stat.st_size,
            bucket_count, f"{start_sec:.3f}",
            f"{duration_sec:.3f}" if duration_sec is not None else "full",
        )
        target = self.folder / "waveforms" / f"{key}.json"
        if target.is_file():
            try:
                data = json.loads(target.read_text(encoding="utf-8"))
                if isinstance(data, list) and len(data) == bucket_count:
                    return [float(value) for value in data]
            except (OSError, ValueError, TypeError):
                pass
        peaks = extract_waveform_peaks(
            source,
            bucket_count=bucket_count,
            start_sec=start_sec,
            duration_sec=duration_sec,
            ffmpeg_bin=str(self.ffmpeg_bin),
        )
        if not peaks:
            return []
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(peaks), encoding="utf-8")
            self.prune()
        except OSError:
            pass
        return peaks
