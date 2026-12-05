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
- 6053f97 (Item 2 editing fixes: trim clamp, frame-accurate trim, shortcut crash)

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

## Item 2 — Clip trim/move/razor/undo-redo — DONE

- Trim: dragging a clip edge updates the in/out points and the duration. The
  visible source window can no longer leave the media: `source_duration_ms`
  is stored on import/drop and `trim_clip()` clamps `in`/`out` to it (plus
  frame quantization of the trim result).
- Move: dragging a clip changes start (and track). Overlaps are rejected, so
  the clip stops at the last valid position. Snapping follows the Snap toggle.
- Razor: razor-tool click splits the clip under the cursor (selected or not).
  `S` splits at the playhead (the selected clip when the playhead is inside
  it, otherwise the clip under the playhead).
- Undo/Redo: trim, move and razor each push one undo entry. Toolbar Undo/Redo
  and Ctrl+Z / Ctrl+Shift+Z restore them.
- Fixed a Windows-only bug: with PySide6 6.12 `int(event.modifiers())` raises
  TypeError (`KeyboardModifier` enum), so every keyboard shortcut failed and
  the app opened an "Unsaved Changes" dialog. Now converted through `.value`.
- Real Windows app checks with real mouse events (pyautogui; screenshots in
  `C:\temp\talib-shots`):
  - trim end -200 px: Out 8000 -> 6033 ms.
  - extend end past the source: clamped at 8000 ms (not 10000+).
  - move +300 px: Start 0 -> 3000 ms; undo -> 0 ms.
  - razor click: 2 -> 3 clips; undo -> 2.
  - `S` at the playhead without selection: 2 -> 3 clips; undo -> 2.
  - `S` at the playhead with the clip selected: 2 -> 3 clips; undo -> 2.
  - preview refresh after move/undo: pixel-grid diff of the preview area goes
    black when the clip moves away from the playhead and returns exactly on
    undo.
- Full suite: 517 tests, 0 failures, 16 skipped.

### Not verified by me (user se verify karwao)

- Preview/export "right position" after a TRIM or RAZOR specifically (preview
  refresh was pixel-verified for move/undo; trim/razor use the same signal
  path).
- The exported file plays in VLC.
- A hard crash (ucrtbase `0xc0000409` fail-fast) happened twice during heavy
  automated UIA probing. It could not be reproduced in isolation afterwards
  (trim, undo, clicks, UIA reads all survived), so it is not yet explained.

## Item 3 — Audio volume/music/mute/solo — PENDING

## Item 4 — Dissolve transition — PENDING

## Item 5 — Per-clip titles — PENDING

## Item 6 — Grade + LUT import — PENDING

## Item 7 — Slow motion/speed — PENDING

## Item 8 — 1080p export/progress/cancel/playback — PENDING

## Item 9 — Multi-track live preview compositing — PENDING (last)
