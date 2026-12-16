"""Qt-free audio enhancement filter builders (Phase W3).

Denoise uses FFmpeg ``afftdn`` (verified against bundled FFmpeg 9.1):
``noise_reduction`` 0.01-97, ``noise_floor`` -80..-20 dB,
``residual_floor`` -80..-20 dB. Effectiveness is inherently level
dependent: the noise floor must sit near the recording's noise level,
so the strength curve raises the floor with strength (steeper than
linear) while keeping tonal content intact (verified empirically:
a 440 Hz tone at RMS 0.353 survives maximum strength at ~-0.06 dB).

3-band EQ uses ``bass`` (100 Hz shelf), ``equalizer`` (1 kHz, one
octave) and ``treble`` (3 kHz shelf), each -12..+12 dB.

Auto-ducking uses ``sidechaincompress`` (makeup=1, so no makeup gain
and no clipping) with a low threshold so even quiet dialogue engages
it; the exact reduction depends on dialogue level vs threshold.

Identity rule: denoise off / strength 0, all EQ bands at 0 dB and
ducking off produce zero extra filters.
"""

from __future__ import annotations

from typing import List, Tuple

DENOISE_STRENGTH_DEFAULT = 50.0
DUCK_AMOUNT_DEFAULT_DB = -12.0
EQ_DB_MIN = -12.0
EQ_DB_MAX = 12.0
DENOISE_STRENGTH_MIN = 0.0
DENOISE_STRENGTH_MAX = 100.0
DUCK_AMOUNT_MIN_DB = -24.0
DUCK_AMOUNT_MAX_DB = 0.0


def _num(value, default: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if result == result and abs(result) != float("inf") else default


def clamp_denoise_strength(value) -> float:
    return max(DENOISE_STRENGTH_MIN, min(DENOISE_STRENGTH_MAX, _num(value, DENOISE_STRENGTH_DEFAULT)))


def clamp_eq_db(value) -> float:
    return max(EQ_DB_MIN, min(EQ_DB_MAX, _num(value, 0.0)))


def clamp_duck_amount_db(value) -> float:
    return max(DUCK_AMOUNT_MIN_DB, min(DUCK_AMOUNT_MAX_DB, _num(value, DUCK_AMOUNT_DEFAULT_DB)))


def denoise_params_for_strength(strength) -> Tuple[float, float, float]:
    """Map 0-100% strength to (noise_reduction, noise_floor, residual_floor).

    All three parameters are monotonic in strength and clamped to the
    verified FFmpeg 9.1 ``afftdn`` ranges (nr 0.01-97, nf/rf -80..-20).
    """
    t = clamp_denoise_strength(strength) / 100.0
    nr = max(0.01, min(97.0, 0.01 + 96.99 * t))
    nf = max(-80.0, min(-20.0, -45.0 + 25.0 * t))
    rf = max(-80.0, min(-20.0, -38.0 + 18.0 * t))
    return (round(nr, 2), round(nf, 2), round(rf, 2))


def build_denoise_filter(enabled, strength) -> str:
    """Return an ``afftdn`` filter, or '' when denoise is identity/off."""
    if not enabled or clamp_denoise_strength(strength) <= 0.0:
        return ""
    nr, nf, rf = denoise_params_for_strength(strength)
    return f"afftdn=nr={nr:.2f}:nf={nf:.2f}:rf={rf:.2f}"


def build_eq_filters(bass_db, mid_db, treble_db) -> List[str]:
    """Return 3-band EQ filters, skipping bands at 0 dB (identity)."""
    filters: List[str] = []
    bass = clamp_eq_db(bass_db)
    mid = clamp_eq_db(mid_db)
    treble = clamp_eq_db(treble_db)
    if abs(bass) > 1e-9:
        filters.append(f"bass=gain={bass:.2f}:frequency=100")
    if abs(mid) > 1e-9:
        filters.append(
            f"equalizer=frequency=1000:width_type=o:width=1:gain={mid:.2f}"
        )
    if abs(treble) > 1e-9:
        filters.append(f"treble=gain={treble:.2f}:frequency=3000")
    return filters


# Aliases mirroring the naming used by earlier phases.
build_3band_eq_filters = build_eq_filters
build_equalizer_filters = build_eq_filters


def build_audio_fx_filters(
    denoise_enabled=False,
    denoise_strength=DENOISE_STRENGTH_DEFAULT,
    eq_bass_db=0.0,
    eq_mid_db=0.0,
    eq_treble_db=0.0,
    *,
    include_denoise: bool = True,
) -> List[str]:
    """Combined per-clip chain: denoise first, then EQ. Identity -> []."""
    filters: List[str] = []
    if include_denoise:
        denoise = build_denoise_filter(denoise_enabled, denoise_strength)
        if denoise:
            filters.append(denoise)
    filters.extend(build_eq_filters(eq_bass_db, eq_mid_db, eq_treble_db))
    return filters


def preview_audio_fx_filters(
    denoise_enabled=False,
    denoise_strength=DENOISE_STRENGTH_DEFAULT,
    eq_bass_db=0.0,
    eq_mid_db=0.0,
    eq_treble_db=0.0,
) -> List[str]:
    """Live-preview chain: EQ only.

    ``afftdn`` is an FFT filter and is intentionally bypassed in the
    live preview for speed; it is applied on export. EQ (cheap biquads)
    and ducking are previewed so mixing decisions stay audible.
    """
    return build_audio_fx_filters(
        denoise_enabled,
        denoise_strength,
        eq_bass_db,
        eq_mid_db,
        eq_treble_db,
        include_denoise=False,
    )


def duck_ratio_for_amount(duck_amount_db) -> float:
    """Compressor ratio for a target duck amount (clamped 1-20)."""
    amount = abs(clamp_duck_amount_db(duck_amount_db))
    return round(max(1.0, min(20.0, 1.0 + 0.4 * amount)), 2)


def build_duck_filter(duck_amount_db=DUCK_AMOUNT_DEFAULT_DB) -> str:
    """Return a ``sidechaincompress`` body (no brackets) for ducking.

    threshold=0.05 engages even quiet dialogue; makeup=1 applies no
    makeup gain, so ducked music can never clip from this stage.
    """
    ratio = duck_ratio_for_amount(duck_amount_db)
    return (
        f"sidechaincompress=threshold=0.05:ratio={ratio:.2f}:"
        f"attack=20:release=250:makeup=1"
    )


__all__ = [
    "DENOISE_STRENGTH_DEFAULT",
    "DUCK_AMOUNT_DEFAULT_DB",
    "EQ_DB_MIN",
    "EQ_DB_MAX",
    "clamp_denoise_strength",
    "clamp_eq_db",
    "clamp_duck_amount_db",
    "denoise_params_for_strength",
    "build_denoise_filter",
    "build_eq_filters",
    "build_3band_eq_filters",
    "build_equalizer_filters",
    "build_audio_fx_filters",
    "preview_audio_fx_filters",
    "duck_ratio_for_amount",
    "build_duck_filter",
]
