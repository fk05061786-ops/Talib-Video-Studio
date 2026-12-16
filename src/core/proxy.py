"""Proxy media paths, state and FFmpeg generation helpers (Qt-free)."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Tuple

from src.core.ffmpeg_runner import no_window_creationflags

try:
    from src.utils.packaging import user_cache_dir
except Exception:  # pragma: no cover - packaging is Qt-free/stdlib only
    user_cache_dir = None  # type: ignore[assignment]

# Video codecs that QMediaPlayer on Windows often cannot decode (black
# Source/Program previews), plus heavy-file thresholds for auto-proxy.
INCOMPATIBLE_VIDEO_CODECS = {"hevc", "h265", "vp9", "av1", "vp8"}
HEAVY_BITRATE_BPS = 25_000_000
FULL_HD_PIXELS = 1920 * 1080


def default_proxy_dir() -> Path:
    """Return the user-writable auto-proxy dir under the app cache."""
    if user_cache_dir is not None:
        try:
            return Path(user_cache_dir()) / "proxies"
        except Exception:
            pass
    import tempfile

    return Path(tempfile.gettempdir()) / "TalibVideoStudio" / "cache" / "proxies"


def _info_get(info: Any, key: str, default: Any = None) -> Any:
    if info is None:
        return default
    if isinstance(info, dict):
        return info.get(key, default)
    return getattr(info, key, default)


def _info_dims(info: Any) -> tuple[int, int]:
    width = _info_get(info, "width", 0) or 0
    height = _info_get(info, "height", 0) or 0
    try:
        width = int(float(width))
    except (TypeError, ValueError):
        width = 0
    try:
        height = int(float(height))
    except (TypeError, ValueError):
        height = 0
    if width <= 0 or height <= 0:
        resolution = str(_info_get(info, "resolution", "") or "")
        if "x" in resolution:
            try:
                w_text, _, h_text = resolution.partition("x")
                width = int(float(w_text))
                height = int(float(h_text))
            except (TypeError, ValueError):
                pass
    return width, height


def needs_proxy(info: Any) -> bool:
    """True when *info* (dict or MediaClip-like) needs an H.264 proxy.

    Triggers: larger than 1920x1080, HEVC/H.265/VP9/AV1 codec, 10-bit
    pixel format (e.g. ``yuv420p10le``), or overall bitrate > 25 Mbps.
    Unknown/empty info never triggers (legacy mocks stay direct).
    """
    if info is None:
        return False
    width, height = _info_dims(info)
    if width > 1920 or height > 1080 or (width and height and width * height > FULL_HD_PIXELS):
        return True
    codec = str(_info_get(info, "video_codec", "") or "").lower()
    if codec in INCOMPATIBLE_VIDEO_CODECS:
        return True
    pix_fmt = str(_info_get(info, "pix_fmt", "") or "").lower()
    if "10" in pix_fmt:
        return True
    try:
        bit_rate = int(float(_info_get(info, "bit_rate", 0) or 0))
    except (TypeError, ValueError):
        bit_rate = 0
    return bit_rate > HEAVY_BITRATE_BPS


def is_incompatible_for_preview(info: Any) -> bool:
    """Alias: preview (QMediaPlayer) struggles -> route via proxy."""
    return needs_proxy(info)


def choose_proxy_resolution(info: Any) -> str:
    """Pick 1280x720 for >=1440p sources, else 960x540."""
    width, height = _info_dims(info)
    if width >= 2560 or height >= 1440:
        return "1280x720"
    return "960x540"


def cache_proxy_path_for(source: str | Path, folder: str | Path | None = None) -> Path:
    """Proxy path under the LOCALAPPDATA cache (auto-proxy location)."""
    return proxy_path_for(source, folder if folder is not None else default_proxy_dir())


@dataclass(frozen=True)
class ProxySettings:
    """Proxy editing configuration."""

    enabled: bool = False
    scale: float = 0.5
    resolution: str = "960x540"
    folder: str = "proxies"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "scale": float(self.scale),
            "resolution": self.resolution,
            "folder": self.folder,
        }


def normalize_proxy(data: Any = None) -> ProxySettings:
    """Build clamped :class:`ProxySettings` from a dict or settings object."""
    base = ProxySettings()
    if data is None:
        return base
    if isinstance(data, ProxySettings):
        values = data.to_dict()
    elif isinstance(data, dict):
        values = data
    else:
        values = {
            "enabled": getattr(data, "enabled", False),
            "scale": getattr(data, "scale", 0.5),
            "resolution": getattr(data, "resolution", "960x540"),
            "folder": getattr(data, "folder", "proxies"),
        }
    try:
        scale = float(values.get("scale", 0.5))
    except (TypeError, ValueError):
        scale = 0.5
    return ProxySettings(
        enabled=bool(values.get("enabled", False)),
        scale=max(0.1, min(1.0, scale)),
        resolution=str(values.get("resolution", "960x540") or "960x540"),
        folder=str(values.get("folder", "proxies") or "proxies"),
    )


def proxy_path_for(
    source: str | Path, folder: str | Path = "proxies", suffix: str = "_proxy.mp4"
) -> Path:
    """Return the proxy path for *source*, keeping its basename."""
    source_path = Path(source)
    directory = Path(folder)
    if not directory.is_absolute():
        directory = source_path.parent / directory
    return directory / f"{source_path.stem}{suffix}"


def build_proxy_command(
    source: str | Path,
    output: str | Path,
    resolution: str = "960x540",
    ffmpeg_bin: str = "ffmpeg",
) -> list[str]:
    """Build an FFmpeg command that creates a lightweight H.264 proxy."""
    try:
        width, height = (int(part) for part in resolution.lower().split("x"))
        if width <= 0 or height <= 0:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError(f"Invalid proxy resolution '{resolution}'")
    return [
        ffmpeg_bin,
        "-y",
        "-i",
        str(source),
        "-vf",
        f"scale={width}:{height}",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "28",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "64k",
        str(output),
    ]


def generate_proxy(
    source: str | Path,
    output: str | Path,
    resolution: str = "960x540",
    ffmpeg_bin: str = "ffmpeg",
) -> Tuple[bool, str]:
    """Generate a proxy file, returning ``(success, message)``."""
    source_path = Path(source)
    if not source_path.is_file():
        return False, f"Source media not found: {source_path}"
    try:
        command = build_proxy_command(source_path, output, resolution, ffmpeg_bin)
    except ValueError as exc:
        return False, str(exc)
    output_path = Path(output)
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return False, f"Could not create proxy directory: {exc}"
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, check=False,
            creationflags=no_window_creationflags(),
        )
    except (OSError, FileNotFoundError):
        return False, f"FFmpeg binary not found: '{ffmpeg_bin}'"
    if result.returncode != 0:
        return False, result.stderr.strip() or "FFmpeg reported an error while creating proxy."
    return True, str(output_path)


class ProxyManager:
    """Resolve source media to proxies and generate them on demand."""

    def __init__(
        self, settings: Any = None, ffmpeg_bin: str = "ffmpeg"
    ) -> None:
        self.settings = normalize_proxy(settings)
        self.ffmpeg_bin = ffmpeg_bin

    def set_settings(self, settings: Any) -> None:
        self.settings = normalize_proxy(settings)

    def path_for(self, source: str | Path) -> Path:
        return proxy_path_for(source, self.settings.folder)

    def resolve(self, source: str | Path) -> Path:
        """Return the proxy when enabled and present, otherwise the source."""
        if not self.settings.enabled:
            return Path(source)
        candidate = self.path_for(source)
        if candidate.is_file():
            return candidate
        # Auto-proxies live in the LOCALAPPDATA cache even when the
        # manual/export folder is the relative 'proxies' folder.
        cache_candidate = cache_proxy_path_for(source)
        if cache_candidate != candidate and cache_candidate.is_file():
            return cache_candidate
        return Path(source)

    def ensure(
        self, source: str | Path, resolution: str | None = None
    ) -> Tuple[bool, str]:
        """Ensure a proxy exists; generate it when missing."""
        target = self.path_for(source)
        if target.is_file():
            return True, str(target)
        return generate_proxy(
            source,
            target,
            resolution or self.settings.resolution,
            self.ffmpeg_bin,
        )

    def ensure_all(
        self, sources
    ) -> Tuple[list, list]:
        """Ensure proxies for every source, in order, de-duplicated.

        Returns ``(ready, failures)`` where *ready* holds proxy paths for
        sources whose proxy now exists (pre-existing proxies are reused
        without re-encoding) and *failures* holds ``(source, message)``
        pairs for sources that could not be proxied.
        """
        ready: list = []
        failures: list = []
        seen: set = set()
        for source in sources:
            key = str(Path(source))
            if key in seen:
                continue
            seen.add(key)
            ok, message = self.ensure(source)
            if ok:
                ready.append(message)
            else:
                failures.append((str(source), message))
        return ready, failures
