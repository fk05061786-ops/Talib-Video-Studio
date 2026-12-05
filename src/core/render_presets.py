"""Qt-free standard NLE export presets for Talib Video Studio.

Provides render presets (YouTube, Shorts, HEVC, Masters, Drafts) with strict
validation. Presets describe *what* to render; the export engine decides
whether the requested encoder is actually available on this machine.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class RenderPreset:
    """Settings for a specific export target."""

    name: str
    width: int
    height: int
    fps: float
    video_bitrate: str = "8M"
    audio_bitrate: str = "128k"
    codec: str = "libx264"
    audio_codec: str = "aac"
    pixel_format: str = "yuv420p"
    container: str = "mp4"
    crf: Optional[int] = None
    encoder_preset: str = "medium"
    audio_only: bool = False

    def __post_init__(self) -> None:
        """Validate preset parameters."""
        if self.audio_only:
            if not self.audio_codec:
                raise ValueError("Audio-only presets need an audio codec")
            return
        if self.width <= 0 or self.width % 2 != 0:
            raise ValueError(f"Width must be positive and even: {self.width}")
        if self.height <= 0 or self.height % 2 != 0:
            raise ValueError(f"Height must be positive and even: {self.height}")
        if self.fps <= 0:
            raise ValueError(f"FPS must be positive: {self.fps}")


PRESETS: Dict[str, RenderPreset] = {
    "youtube_1080p": RenderPreset("YouTube 1080p", 1920, 1080, 30.0, "12M"),
    "youtube_1080p_60": RenderPreset("YouTube 1080p60", 1920, 1080, 60.0, "15M"),
    "youtube_4k": RenderPreset("YouTube 4K", 3840, 2160, 30.0, "45M"),
    "shorts_9_16": RenderPreset("Shorts/Reels 1080x1920", 1080, 1920, 30.0, "12M"),
    "draft_720p": RenderPreset("Draft Preview 720p", 1280, 720, 30.0, "5M"),
    "youtube_720p": RenderPreset("YouTube 720p", 1280, 720, 30.0, "6M"),
    "youtube_1440p": RenderPreset("YouTube 1440p", 2560, 1440, 30.0, "20M"),
    "hevc_1080p": RenderPreset(
        "HEVC 1080p (H.265)", 1920, 1080, 30.0, "", "192k", "libx265", "aac",
        "yuv420p", "mp4", 21, "slow",
    ),
    "hevc_4k": RenderPreset(
        "HEVC 4K (H.265)", 3840, 2160, 30.0, "", "192k", "libx265", "aac",
        "yuv420p", "mp4", 24, "slow",
    ),
    "master_hq": RenderPreset(
        "Master (High Quality)", 1920, 1080, 30.0, "", "320k", "libx264", "aac",
        "yuv420p", "mp4", 16, "slow",
    ),
    "audio_only": RenderPreset(
        "Audio only (AAC)", 0, 0, 0, "", "192k", "libx264", "aac",
        "yuv420p", "m4a", None, "medium", True,
    ),
    "prores_intermediate": RenderPreset(
        "ProRes 422 HQ Intermediate", 1920, 1080, 30.0, "", "",
        "prores_ks", "pcm_s16le", "yuv422p10le", "mov", None, "medium", False,
    ),
}


def get_preset(key: str) -> Optional[RenderPreset]:
    """Return a preset by key or None."""
    return PRESETS.get(key.lower())


def list_presets() -> Dict[str, str]:
    """Return a map of key to descriptive name."""
    return {k: p.name for k, p in PRESETS.items()}


def preset_choices() -> Dict[str, Optional[str]]:
    """Return UI labels mapped to preset keys (``None`` for custom)."""
    choices: Dict[str, Optional[str]] = {"Custom": None}
    for key, name in list_presets().items():
        choices[name] = key
    return choices


def preset_output_suffix(key: str) -> Optional[str]:
    """Return the file extension a preset expects (e.g. ``".m4a"``)."""
    preset = get_preset(str(key or ""))
    return f".{preset.container}" if preset else None


def preset_to_export_settings(key: str) -> Optional[Dict[str, Any]]:
    """Convert a preset key into export settings, or ``None`` when unknown."""
    preset = get_preset(str(key))
    if preset is None:
        return None
    settings: Dict[str, Any] = {
        "preset": str(key).lower(),
        "video_bitrate": preset.video_bitrate,
        "audio_bitrate": preset.audio_bitrate,
        "codec": preset.codec,
        "audio_codec": preset.audio_codec,
        "container": preset.container,
        "pixel_format": preset.pixel_format,
    }
    if preset.audio_only:
        settings["audio_only"] = True
    else:
        settings["resolution"] = f"{preset.width}x{preset.height}"
        settings["fps"] = int(preset.fps)
    if preset.crf is not None:
        settings["crf"] = preset.crf
        settings["encoder_preset"] = preset.encoder_preset
    return settings
