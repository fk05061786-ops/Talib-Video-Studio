# Talib Video Studio 1.0.0rc1 — M9 release notes

**Status: Conditional release candidate** (not production-ready; Windows/GPU
unverified on this host; see known limitations).

## Highlights

- M0–M8 preserved. M9 closes reproducible Phase-1 review findings.
- `ExportGuard` thread-safe; `_is_exporting` cleanup on every path;
  `_output_index` last-match + output!=input; NaN/invalid numeric rejection;
  `temp_output_path` edge cases; `clear_encoder_cache` after FFmpeg config;
  combo synchronization; proxy from panel + per-clip; `normalize_clips`
  span-only; ffprobe audio contract; software encoder verification; CPU
  fallback; `fontweight=bold` stripped (export + preview); fractional FPS.
- `prores_intermediate` named preset when `prores_ks` is supported;
  ProRes `yuv422p10le`, `pcm_s16le`, `.mov`, **no H.264 CRF**.
- Application version `1.0.0rc1`; About dialog.
- Reproducible Windows packaging docs; expanded PyInstaller hiddenimports.

## Export presets

720p/1080p/1440p/4K H.264, 60 fps, Shorts, draft, HEVC, master HQ, audio-only,
ProRes intermediate. See `src/core/render_presets.py`.

## Codecs / FFmpeg

libx264/libx265 verified on FFmpeg 6.1.1 + 9.1; ProRes `prores_ks` verified;
DNxHD present where advertised; hardware advertised but not used unless a
test-encode succeeds; CPU `libx264` fallback. Not claiming GPU acceleration.

## Tests

See final M9 report. No commit. Backup `/root/TVS-backups/`.

## Known limitations

See `docs/M9_RELEASE_CHECKLIST.md` + final report. Windows EXE not launched;
QtMultimedia not verified on Windows; no GPU; offscreen Linux != Windows.
