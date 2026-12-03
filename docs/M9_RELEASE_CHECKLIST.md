# M9 release checklist

Release status target: **conditional release candidate** unless critical
issues remain. Not production-ready on this host. Windows/GPU unverified.

## Phase 1 — known findings

- [ ] Re-run full suite. Confirm no new failures.
- [ ] Confirm `ExportGuard` is thread-safe and released on every
  completion/failure/cancellation path.
- [ ] Confirm `_is_exporting` resets on every path.
- [ ] Confirm `_output_index` uses last match + output!=input.
- [ ] Confirm NaN/invalid numeric settings rejected.
- [ ] Confirm `temp_output_path` edge cases.
- [ ] Confirm `clear_encoder_cache` called on FFmpeg config change.
- [ ] Confirm combo synchronization (resolution + preset + fps).
- [ ] Confirm proxy generation + proxy application.
- [ ] Confirm `normalize_clips` span-only.
- [ ] Confirm ffprobe audio contract (`True`/`False` + `RuntimeWarning`).
- [ ] Confirm software encoder verification + CPU fallback.
- [ ] Confirm `fontweight=bold` stripped (export + preview).
- [ ] Confirm fractional FPS preserved.
- [ ] Confirm `prores_intermediate` if `prores_ks` supported; no H.264 CRF on
  ProRes; `yuv422p10le`; `pcm_s16le`; `.mov`.

## Phase 2 — regression

- [ ] PySide6 venv + FFmpeg 6.1.1.
- [ ] system Python + FFmpeg 6.1.1.
- [ ] system Python + FFmpeg 9.1.
- [ ] system Python without FFmpeg.
- [ ] `python3 -m compileall -q src`.
- [ ] `git diff --check`.
- [ ] record exact counts (Ran/skipped/failed/errors). Do not hide skipped.

## Phase 3 — real export QA

- [ ] single video clip; multiple video tracks; color grading; chroma key;
  text overlays; opacity; transitions; mixed audio; variable speeds;
  fractional FPS; combined effects; long sequences.
- [ ] `ffprobe`: duration, resolution, frame rate, audio stream, codec,
  `pix_fmt`. `ffmpeg -v error -i out -f null -` decodable.
- [ ] output duration; resolution; frame rate; audio stream; A/V sync; file
  integrity; transition correctness; text appearance; output decodability.
- [ ] no `.part`; cancellation no corrupt final; no orphan FFmpeg.
- [ ] `.tvs` save/reopen. ProRes/DNxHD/ProRes intermediate if present.

## Phase 4 — GUI

- [ ] main window launch; project create/open; media import; timeline edit;
  preview playback; pause/resume; scrub; audio; export dialog; progress;
  cancellation; save/reopen; dirty close confirmation.
- [ ] real display + QtMultimedia backend; real GUI playback. Offscreen
  Linux != Windows. Report exact limitation.

## Phase 5 — Windows packaging

- [ ] `scripts/build_exe.py`; `talib_video_studio.spec`; FFmpeg `bin/`;
  QtMultimedia; `PySide6.QtMultimedia(Widgets)`; `QtNetwork`; fonts; icon;
  `.env.hub`; `theme.qss`; resource paths.
- [ ] build + launch EXE on Windows; smoke `docs/deployment.md`.
- [ ] without Windows: only config validated; no Windows claim.

## Phase 6 — release quality

- [ ] application version (`src.__version__`, `APP_VERSION`, About).
- [ ] About dialog.
- [ ] default project location; default export location.
- [ ] error handling; missing FFmpeg message; missing codec message.
- [ ] startup; clean shutdown; project compatibility; backup/recovery.
- [ ] `docs/M9_RELEASE_NOTES.md`; this checklist.
- [ ] no critical issue => **Not ready**; critical unverified Windows/GPU =>
  **Conditional release candidate** at best.

## Strict rules

No `git reset`/`git clean`; no commit; preserve all files; no GPU claim; no
Windows claim; no performance claim without benchmarks.
