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

## Commits after Item 1

Written one per line:

- 4b81af1 (error-log traceback)
- 2c64054 (Windows fake-ffmpeg tests)
- 5cf9fc0 (timeline asset guard + worker shutdown)
- 8619905 (preview seek-units + pipe short-read fix)
- 472c901 (Color dock default raise)

## Preview root causes (listed separately so they do not repeat)

- (a) Seek units mismatch: milliseconds and frame number were mixed in the
  seek call, so the wrong position was requested.
- (b) Windows pipe short reads: FFmpeg can return a partial frame on a Windows
  pipe, so the reader must loop until the whole frame is read.

## Verified

- Brightness 0: average RGB 126.68. Brightness +57: average RGB 191.00.
- Suite: 516 tests, 0 failures, 16 skipped.

## USER MANUAL TEST PENDING

Only automation has verified this so far. The user still has to check by hand
in the real Windows app:

- Video actually shows in the preview.
- Brightness changes from the Color tab.
- Audio is audible when pressing Play.
- Razor and Undo work.
- The exported file plays in VLC.

## LEARNED RULES

- Passing tests on Linux/offscreen does not mean it works on Windows.
- Verify every item with the real Windows app.

## Item 2 — Clip trim/move/razor/undo-redo — BLOCKED

Blocked until the user gives OK on the manual test above.

## Item 3 — Audio volume/music/mute/solo — PENDING

## Item 4 — Dissolve transition — PENDING

## Item 5 — Per-clip titles — PENDING

## Item 6 — Grade + LUT import — PENDING

## Item 7 — Slow motion/speed — PENDING

## Item 8 — 1080p export/progress/cancel/playback — PENDING

## Item 9 — Multi-track live preview compositing — PENDING (last)
