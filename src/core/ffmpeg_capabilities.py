"""Qt-free detection of the FFmpeg encoders this machine can really use.

Listing an encoder is not proof that it works: a build may advertise
``h264_nvenc`` while the machine has no GPU, or the driver may refuse the
device. Every hardware encoder is therefore verified with a tiny real test
encode before it is offered, and callers get an honest fallback to a CPU
encoder with a message explaining what happened.
"""

from __future__ import annotations

import subprocess
from functools import lru_cache
from typing import Dict, List, Optional, Set, Tuple

from src.core.ffmpeg_runner import no_window_creationflags

HARDWARE_MARKERS = ("nvenc", "qsv", "vaapi", "amf", "videotoolbox", "v4l2m2m")
_CPU_FALLBACK = "libx264"

# Encoders that accept a constant-quality ``-crf`` instead of a bitrate.
CRF_CODECS = ("libx264", "libx265", "libvpx-vp9", "libsvtav1", "libaom-av1")

_HARDWARE_PREFERENCE = (
    "h264_nvenc", "h264_qsv", "h264_amf", "h264_vaapi",
    "hevc_nvenc", "hevc_qsv", "hevc_amf", "hevc_vaapi",
)


def _parse_encoders(text: str) -> Set[str]:
    names: Set[str] = set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("V") or " " not in line:
            continue
        name = line.split()[1]
        if name and not name.startswith("="):
            names.add(name)
    return names


@lru_cache(maxsize=8)
def list_video_encoders(ffmpeg_bin: str = "ffmpeg") -> Set[str]:
    """Return the video encoder names the FFmpeg build advertises."""
    try:
        result = subprocess.run(
            [str(ffmpeg_bin), "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
            creationflags=no_window_creationflags(),
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    return _parse_encoders((result.stdout or "") + (result.stderr or ""))


def is_hardware_encoder(name: str) -> bool:
    """Return whether an encoder name looks like a hardware encoder."""
    lowered = str(name).lower()
    return any(marker in lowered for marker in HARDWARE_MARKERS)


def hardware_encoders(ffmpeg_bin: str = "ffmpeg") -> List[str]:
    """Return advertised hardware encoders, sorted by name."""
    return sorted(
        name for name in list_video_encoders(ffmpeg_bin)
        if is_hardware_encoder(name)
    )


@lru_cache(maxsize=32)
def encoder_works(ffmpeg_bin: str, encoder: str) -> bool:
    """Verify an encoder with a real one-frame encode.

    The probe frame is 256x256, not smaller: some hardware encoders
    (AMD AMF) refuse tiny frames such as 64x64 even though they encode
    real resolutions fine, which made working encoders look unusable.
    """
    try:
        result = subprocess.run(
            [
                str(ffmpeg_bin), "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
                "-frames:v", "1", "-c:v", str(encoder),
                "-f", "null", "-",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            creationflags=no_window_creationflags(),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


@lru_cache(maxsize=32)
def usable_hardware_encoders(ffmpeg_bin: str = "ffmpeg") -> Dict[str, bool]:
    """Map each advertised hardware encoder to whether a test encode worked."""
    return {
        name: encoder_works(ffmpeg_bin, name)
        for name in hardware_encoders(ffmpeg_bin)
    }


def resolve_encoder(
    ffmpeg_bin: str,
    requested: Optional[str],
    fallback: str = _CPU_FALLBACK,
) -> Tuple[str, str]:
    """Return ``(encoder, note)`` for a requested encoder.

    The requested encoder is used when the build advertises it and a test
    encode proves it works. Hardware encoders that fail are replaced by the
    CPU fallback with an explanatory note; unknown encoders are replaced
    silently because the caller simply asked for something unavailable.
    """
    wanted = str(requested or fallback)
    available = list_video_encoders(ffmpeg_bin)

    def _fallback(note: str) -> Tuple[str, str]:
        # Verify the CPU fallback really works before offering it.
        if available and fallback not in available:
            note += f" Fallback '{fallback}' is not listed in this FFmpeg build."
        elif not encoder_works(ffmpeg_bin, fallback):
            note += f" Fallback '{fallback}' could not be verified on this system."
        return fallback, note

    if available:
        if wanted not in available:
            if wanted == fallback:
                return _fallback("")
            return _fallback(
                f"Encoder '{wanted}' is not available in this FFmpeg build; "
                f"using {fallback} instead."
            )
        # `wanted` is listed; fall through to the verification checks below.
    if not is_hardware_encoder(wanted):
        # Verify software encoders too, not just hardware.
        if encoder_works(ffmpeg_bin, wanted):
            return wanted, ""
        return _fallback(
            f"Encoder '{wanted}' could not be verified on this system; "
            f"using {fallback} instead."
        )
    if encoder_works(ffmpeg_bin, wanted):
        return wanted, ""
    return _fallback(
        f"Hardware encoder '{wanted}' is not usable on this system; "
        f"using {fallback} instead."
    )


def verified_hardware_encoder(ffmpeg_bin: str = "ffmpeg") -> Optional[str]:
    """Return the best hardware encoder that really works here, if any."""
    available = list_video_encoders(ffmpeg_bin)
    for name in _HARDWARE_PREFERENCE:
        if name in available and encoder_works(ffmpeg_bin, name):
            return name
    return None


def clear_encoder_cache() -> None:
    """Invalidate cached encoder lists / test-encodes after FFmpeg changes."""
    list_video_encoders.cache_clear()
    encoder_works.cache_clear()
    usable_hardware_encoders.cache_clear()


__all__ = [
    "CRF_CODECS",
    "clear_encoder_cache",
    "HARDWARE_MARKERS",
    "encoder_works",
    "hardware_encoders",
    "is_hardware_encoder",
    "list_video_encoders",
    "resolve_encoder",
    "usable_hardware_encoders",
    "verified_hardware_encoder",
]
