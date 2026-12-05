# Windows Progress

Project: `C:\Users\asus\MasterWorkspace\projects\Talib-Video-Studio-main`
Rule: one item at a time, report, wait for `OK`. No git push, no reset/clean.
Original `Talib-Video-Studio` folder and user media stay untouched.

## Item 1 — Timeline thumbnails/waveforms off the GUI thread — DONE

- `_AssetWorker` (`QRunnable`) + `QThreadPool` (2 workers) generate timeline
  thumbnails and waveforms.
- Results return as paths/peaks; `QPixmap` creation and widget updates happen
  on the GUI thread through the `ready` signal.
- Duplicate jobs are suppressed; an epoch counter drops results after
  `set_asset_bins()`.
- Real Windows check with a 20 s / 18.8 MB 1280x720 clip:
  `add_clip_to_timeline()` returned in 0.0016 s, the event loop processed 292
  iterations while FFmpeg worked, and 16 thumbnails appeared after 3.3 s.
- Full suite: 515 tests, 0 failures, 20 skipped (POSIX-only tests).
- EXE rebuilt and launch-tested on Windows:
  `dist\TalibVideoStudio\TalibVideoStudio.exe`.

### Skipped tests (all POSIX-only)

All 20 create a fake `#!/bin/sh` executable and `chmod(0o755)` it. Windows
cannot execute those files (`WinError 193`), so they are skipped. Real FFmpeg
equivalents were run instead and passed:

- export real MP4, real audio-only export
- encoder hardware markers, CRF codec list, failing-HW fallback
- probe missing, detect missing, explicit config override, default config path
- real render progress

Skipped groups:

- `test_export_functional.TestExportExecution`: 4 (cancel, failed export,
  ffmpeg error details, proxy generation).
- `test_ffmpeg_capabilities.TestEncoderDetection`: 3 (list encoders, encoder
  works, usable hardware encoders).
- `test_ffmpeg_capabilities.TestResolveEncoder`: 3 (CPU encoder, parser header,
  unknown encoder fallback).
- `test_ffmpeg_manager.TestProbeBinary`: 2 (probe success/failure).
- `test_ffmpeg_manager.TestFFmpegManager`: 4 (bundled binaries, configure
  persist/reload, detect from PATH, status text versions).
- `test_ffmpeg_runner.TestRunFFmpeg`: 4 (success, failure, cancel, bounded
  stderr tail).

## Item 2 — Clip trim/move/razor/undo-redo — PENDING

Wait for `OK`.

## Item 3 — Audio volume/music/mute/solo — PENDING

## Item 4 — Dissolve transition — PENDING

## Item 5 — Per-clip titles — PENDING

## Item 6 — Grade + LUT import — PENDING

## Item 7 — Slow motion/speed — PENDING

## Item 8 — 1080p export/progress/cancel/playback — PENDING

## Item 9 — Multi-track live preview compositing — PENDING (last)
