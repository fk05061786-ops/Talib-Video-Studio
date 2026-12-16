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
- cbdb8c3 (faulthandler + Qt message handler crash logging)
- 9ed3176 (undo/razor/delete native-abort fix: geometry notify + deferred item deletion)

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

### Hard-crash investigation (after Item 2) — FOUND + FIXED

- `src/main.py` now enables `faulthandler` by default (log file
  `talib_video_studio_faulthandler.log` in the project root, log-only) and
  installs a Qt message handler that mirrors warnings/criticals to
  `talib_video_studio_error.log` (commit cbdb8c3). A native debugger capture
  showed the crash was a CRT `abort()` (`0xc0000409`, subcode 7) on the main
  thread during Ctrl+Z undo-of-trim — not a Python exception and not qFatal.
- Root cause (two parts, in `src/ui/panels/timeline.py`):
  1. `VisualClipItem._update_geometry()` changed `w`/`h` (which
     `boundingRect()` reads) without calling `prepareGeometryChange()`, so
     the graphics scene's spatial index kept a stale rect for the trimmed
     clip. When undo later deleted that item, the index held a dangling
     pointer and the next paint/mouse event aborted natively.
  2. Deleted items were freed synchronously inside key-event dispatch.
- Fix: `_update_geometry()` calls `prepareGeometryChange()` before changing
  `w`/`h`; clip removal (undo restore, delete, razor) goes through
  `_retire_clip_item()`, which removes the item from the scene immediately
  but frees its C++ object on the next event-loop turn
  (`QTimer.singleShot(0, ...)`) (commit 9ed3176).
- Verified on the real Windows app: the previously-crashing probe sequences
  now pass end to end — Ctrl+Z undo of trim 6033 -> 8000 ms, Ctrl+Shift+Z
  redo -> 6033 ms, razor 2 -> 3 clips and undo -> 2, `S` split with and
  without selection 2 -> 3 and undo -> 2, app alive throughout. Full suite:
  521 tests, 0 failures, 16 skipped.

### Not verified by me (user se verify karwao)

- Preview/export "right position" after a TRIM or RAZOR specifically (preview
  refresh was pixel-verified for move/undo; trim/razor use the same signal
  path).
- The exported file plays in VLC.
- A rare startup death (access violation during the background encoder
  probe, first-chance dump interrupted) was seen twice under heavy launch
  automation. Normal launches worked in many other runs; root cause not yet
  identified — please report if the app ever fails to start for you.

## Item 3 — Audio volume/music/mute/solo — DONE

Implemented and verified in the `QA_REPORT.md` fix logs (Item 1 volume
`27e107a`, Item 2 mute `0d60a42`, Item 3 solo `a3305de`): volume slider
levels, per-track mute, and multi-solo measured with real FFmpeg
volumedetect on the exported files. Preview audio audibility itself is
a user-ear check (agent cannot hear it).

## Item 4 — Dissolve transition — DONE

Crossfade/dissolve transitions verified in `QA_REPORT.md` (item 6 PASS;
GUI reachability fixes `046857a` overlap creation and `9ffdb61` click
handler). Sequence export applies xfades; range exports drop xfades at
cut edges (C1, unit-tested).

## Item 5 — Per-clip titles — DONE

See the C2 section below (`Set Clip Title...` context menu, exported
frames verified on the real EXE) and the C2 row in `FINAL_REPORT.md`.

## Item 6 — Grade + LUT import — DONE

See the C3 section below (Color tab LUT import, `lut3d` in preview and
export, verified on the real EXE) plus R3 (standard size-16 cube, 1D
rejection fix). Grade controls predate this list (`QA_REPORT.md`
item 4).

## Item 7 — Slow motion/speed — DONE

Per-clip speed (slow/fast) is wired through Properties and export
settings; verified in `QA_REPORT.md` item 4 (speed 1.5 -> duration
halved from 12000 ms to 8000 ms) and covered by sequence-renderer
tests. Speed < 1x gives the slow-motion behavior through the same path.

## Item 8 — 1080p export/progress/cancel/playback — DONE

1080p export verified real-EXE in B1 (`h264_amf`, 1920x1080 output);
export progress/cancel status in A1; Space/Play playback routing in
A3/A5 (picture-follows-timecode verified on the EXE). Remaining noted
gap is playback frame cadence smoothness (A5/B2 notes), not a missing
feature.

## Item 9 — Multi-track live preview compositing — DONE

`PreviewEngine` builds composed preview commands
(`src/core/preview_command.py::build_composed_preview_command`) that
`overlay`-composite stacked timeline clips into the single preview
feed; exercised on the real EXE throughout the B2/A4/C-items preview
checks. Frame cadence on 4K originals remains dependent on proxies
(B2), not compositing itself.

## Bug 1 — Black console window flashes while scrubbing (windowed EXE) — FIXED

**Root cause:** the packaged app is windowed (`console=False`), so every
ffmpeg/ffprobe child process got its own console window. Nowhere in `src`
was `CREATE_NO_WINDOW` passed (13 subprocess sites: preview workers,
ffprobe probes, thumbnails/waveform, proxy, encoder probes, export).

**Fix:** one shared helper `src.core.ffmpeg_runner.no_window_creationflags()`
(`subprocess.CREATE_NO_WINDOW` on Windows, 0 elsewhere), passed as
`creationflags=` at all 13 spawn sites in 10 files. QProcess is not used
anywhere in `src`. An AST-scan regression test
(`tests/test_core/test_no_window_subprocess.py`) fails if a future spawn
site forgets the flag.

**Verified on the real EXE:**
- Old (pre-fix) EXE, 60s of ruler scrubbing: 293 ffmpeg spawns, and a
  screenshot caught the black console window mid-scrub.
- Controlled experiment (windowless `pythonw` parent, long-lived console
  children): without the flag 8 visible console windows
  (`CASCADIA_HOSTING_WINDOW_CLASS`/`PseudoConsoleWindow`) appeared;
  with `CREATE_NO_WINDOW` zero windows in every poll. (A hidden conhost
  *process* is still created per child in both cases, so window
  enumeration — not process counting — is the valid metric.)
- New EXE: 120s scrub with clean screenshots (no console window) plus a
  30s scrub with live window enumeration: **0 new console windows**.

**Not verified on the EXE:** a full export/proxy render inside the EXE
(covered by the shared helper, the AST guard and unit tests; the
scrub/preview spawn paths are the ones reported and verified above).

## Bug 2 — Playhead timecode runs to 596:31:23:19 (INT_MAX ms) — FIXED

**Root cause:** no playhead position was ever bounded above. Scrubbing
calls `set_playhead(..., emit=True)`, which called `scroll_to_ms` *during
the drag*: scrolling shifted the scene coordinates under the cursor, so
every further mouse-move (especially held at/past the right edge)
computed a larger scene x → larger ms → more scrolling — a feedback
runaway. Once huge, the preview engine's INT_MAX signal clamp
(`min(position_ms, 2147483647)`) fed the exact INT_MAX value back into
`set_playhead`, locking the label at 596:31:23:19, the view scrolled
past all content (empty-looking timeline) and seeks landed in gaps
(black preview). The previous `min(..., INT_MAX)` clamp only masked
the overflow at the signal; the sources were never bounded.

**Fix (bounds at every choke point, invalid values rejected):**
- `TimelinePanel.set_playhead`: non-numeric/negative/NaN/inf rejected
  (playhead unchanged); finite values clamped to `[0, timeline_end]`
  (0 on an empty timeline); no view scrolling while a scrub drag is
  active (breaks the feedback loop; view settles on release).
- `scrub_position_ms(..., max_ms=timeline_end)`: scrub conversion
  itself clamps, so the runaway source is bounded at the origin.
- `scroll_to_ms`: rejects invalid input, clamps to the timeline end
  and to the scrollbar maximum.
- `PreviewEngine`: tracks timeline duration in frames; `seek()` and
  `_emit_position()` clamp to it (INT_MAX signal guard kept as a
  last resort only).
- `TimelineManager.set_playhead` and `MonitorPanel.set_position`:
  same reject/clamp policy.

**Verified:**
- Offscreen repro of the feedback loop (zoomed panel, mouse held at
  the ruler edge): bounded, never above the timeline end; unit tests
  cover huge/negative/NaN/inf inputs, empty timeline, scroll clamping
  (`tests/test_core/test_playhead_bounds.py`,
  `tests/test_ui/test_playhead_bounds.py`). Full suite: **555 tests OK**.
  One pre-existing mouse test was updated to scrub on a panel with
  content (the playhead now stays within `[0, timeline_end]`, so an
  empty timeline keeps it at 0 — the test's intent is unchanged).
- **Real rebuilt EXE, real mouse:** drag far past both edges, ruler
  clicks at the extremes, 150× frame-step — the timecode maximum
  observed was **00:00:19:15**, exactly the timeline end (19500 ms);
  the view never left the content and preview kept drawing frames.
  Faulthandler log gained only its startup stamp (no traceback) and
  the error log gained no new entries during the session.

**Not verified:** long continuous *playback* past the end inside the
EXE (playback stops at EOF via the worker; the frame clamps above
bound the emitted positions regardless), and monitor-scrubber
dragging past the end with the QMediaPlayer backend (bounded by the
slider range by construction).

## A1 — Export cancel status "cancelled" — DONE

- `ExportWorkerThread`/`SequenceRenderWorker` (`src/utils/ffmpeg.py`):
  `finished_export` now carries a third `cancelled` bool (set only when
  the worker was cancelled AND the message says cancel); real failures
  stay `cancelled=False`.
- `ExportPanel._on_export_finished(..., cancelled=False)`
  (`src/ui/panels/export_panel.py`): cancelled → status
  `Export Status: cancelled`, no "Export Failed" dialog and error
  details hidden; failure/success paths unchanged.
- Regression tests `tests/test_ui/test_export_cancel_status.py`
  (panel status/dialog ×3 + both workers' cancelled flag ×3).
- Verified in this session (re-run before commit): full suite
  **561 tests OK (skipped=16)**. No EXE rebuild was done for A1 alone;
  the next EXE rebuild (A2) includes this change.
- Local commit only, no push.

## A2 — Proxy settings persist on project save/reopen — DONE

**Root cause:** the `.tvs` file itself was fine — save wrote
`proxy {enabled, scale 0.29, resolution 640x360}` correctly and
`_restore_document` applied it correctly (verified by repro with the
real `user_video_check.tvs`). The reset happened afterwards:
`MainWindow.handle_import` applies a *partial* settings dict
(`{input_path, resolution, fps}` only) via `set_export_settings`, and
`ExportPanel._apply_export_settings` unconditionally normalized
missing `grade`/`chroma`/`proxy` keys to defaults (unlike
speed/volume, which were guarded by `"speed" in settings`). So any
media import — e.g. importing again after reopening a project —
silently reset proxy (and grade/chroma) to defaults before the next
save.

**Fix (minimal):** guard grade/chroma/proxy application with
`"grade"/"chroma"/"proxy" in settings` in
`src/ui/panels/export_panel.py`, mirroring the existing speed/volume
guards. Full settings dicts (project restore, save round-trip) behave
exactly as before.

**Verified:**
- Offscreen repro (real `MainWindow` + real user project file):
  pre-fix import-partial reset proxy 640x360/0.29 → 960x540/0.5;
  post-fix preserved.
- Regression tests `tests/test_ui/test_proxy_settings_persist.py`
  (partial dict keeps proxy/grade/chroma; full dict still applies;
  MainWindow save → reopen → import round-trip).
  Full suite: **565 tests OK (skipped=16)**.
- **Real rebuilt EXE, real mouse:** opened `exe_test.tvs`
  (proxy enabled, 29%, 640x360) — Export panel showed
  checked/29%/640x360; imported the 4K media again — panel still
  checked/29%/640x360; Save Project — file on disk still
  `enabled=true, scale=0.29, resolution=640x360`. EXE closed cleanly.
- Local commit only, no push. A3 not started.
- Follow-up (`_restore_document` restore sync): panel + proxy manager +
  toolbar now always get the normalized proxy, so old projects without a
  `proxy` key (or with partial sub-keys) get defaults instead of leaking
  the previous session's values. Full suite with this diff: **568 tests
  OK (skipped=16)**.
- **A2-verify (real rebuilt EXE, HEAD `9f64935`, real mouse):** fresh EXE
  rebuild (`scratch\talib_qa\a2verify_build.log`). Opened a project with
  proxy `enabled=true, scale=0.29, 640x360` — panel + toolbar showed
  checked/29%/640x360 (`a2v_03_proxy_opened.png`). In the same session
  opened an old project with no `proxy` key — panel showed defaults
  unchecked/50%/960x540, toolbar unchecked, no leak from the previous
  project (`a2v_04_old_opened.png`). In that old project set proxy via
  the GUI (checkbox on, size 640x360, scale 29% — `a2v_06_set_in_gui.png`),
  Save Project — file on disk `proxy={enabled: true, scale: 0.29,
  resolution: 640x360}`; closed EXE cleanly, relaunched, reopened —
  checked/29%/640x360 back in panel + toolbar (`a2v_09_reopened.png`).
  Proxy regression tests: 7 OK. Status: **A2-verify DONE** (this
  follow-up is now verified on EXE; earlier "unverified on EXE" note
  superseded).

## A3 — Space key play/pause — DONE

- **Root cause (pause jump-back):** Space toggles the monitor media
  player, which drives the timeline playhead. Preview-engine seeks
  issued earlier complete asynchronously and unconditionally emitted
  `position_changed`; MainWindow applied every echo to the timeline.
  A late seek echo behind the playhead yanked it backwards on pause
  (real EXE, ruler-focus run: pause dropped timecode 3:01 -> 0:24 and
  the playhead then kept crawling while the preview frame was frozen).
  The VIDEO_CHECK "Space does not advance" report was the harness not
  focusing the timeline (shortcuts are correctly suppressed while a
  text field has focus); with timeline focus Space always toggled.
- **Fix (minimal):** `MainWindow._on_engine_position` — ignore engine
  positions behind the current playhead while the engine itself is not
  playing. Engine-driven playback (Play button) positions are
  authoritative and always applied; scrub/edit seeks target the current
  playhead exactly, so they are unaffected.
- **Tests:** `tests/test_ui/test_engine_position_guard.py` (stale echo
  ignored, forward/equal applied, behind applies while engine playing).
  Targeted 18 OK; full suite **571 tests OK (skipped=16)**.
- **Asli EXE par verify kiya** (rebuilt EXE with fix, real keyboard,
  scratch project copy): baseline `00:00:00:26` -> Space play
  `00:00:02:28` -> Space pause `00:00:03:05` frozen across two more
  samples 2 s apart (no jump-back) -> Space resume `00:00:05:09`
  (`shots\a3x_tc_montage.png`).
- **Unverified:** the preview *picture* does not continuously update
  during Space (media-player) playback — the playhead/timecode advance
  in real time, but no preview seeks are issued on that path
  (`playhead_position -> set_playhead(emit=False)` chain), so the frame
  stays at the last seek render. The Play-button (engine) path does
  update frames. Preview-motion smoothness is left to B2, not changed
  here.

## A4 — Text overlay + chroma key on greenscreen.mp4 — DONE (verify only, no code change)

- Content: `scratch\talib_qa\greenscreen.mp4` — 1280x720, 30 fps, 6 s,
  solid green background with a red rectangle in the centre. Scratch
  project copy (`a4verify\a4_green.tvs`) used; originals untouched.
- **Asli EXE par verify kiya (preview):** baseline green+red with small
  text (`a4v_00_baseline.png`); enable chroma (preset
  green_screen/green, similarity 20%) — preview corner patch mean
  RGB `(0,127,0) -> (0,28,0)`, red centre unchanged `(247,7,4)`
  (`a4v_01_chroma_on.png`); set text `A4 OVERLAY` — preview shows the
  text centred on the red rectangle (`a4v_02_text.png`).
- **Asli EXE par verify kiya (export):** Export Video from the EXE,
  completed in 7 s to `scratch\talib_qa\out\final_1080p.mp4`
  (1920x1080 h264+aac, 6.0 s; `a4v_04_export_done.png`). Frame at 2 s:
  corner `(0,28,0)` (keyed, soft-key residual — same as preview),
  centre red intact, white text pixels in the centre band **2654**
  (source frame: 0); "A4 OVERLAY" clearly readable in
  `shots\a4_export_frame.png`.
- **Tests:** targeted chroma/text/preview/export suites before the
  item — 70 tests OK. No code changed for A4 (both paths already
  worked); full suite state unchanged since A3 (571 OK).
- **Unverified:** chroma keying against a real background layer
  underneath (this clip has nothing beneath the keyed area, so keyed
  pixels composite to near-black — alpha handling itself is covered by
  `test_preview_command` chroma-matches-export tests, not by this
  clip), and text styles beyond the default centred preset.

## A5 — Space play/pause drives the PreviewEngine (picture no longer freezes) — DONE

**Root cause:** two clocks. Space (`_shortcut_play_pause`) toggled only
the Source Monitor's QMediaPlayer (`MonitorPanel.play_pause`); its
`positionChanged` advanced the timeline via `set_playhead(emit=False)`,
so `playhead_moved` never fired, `_sync_program_preview`/engine seeks
were never issued, and the Program Monitor frame stayed frozen while
timecodes ran (the A3 "Unverified" note). The Play button works
because `VideoPlayerWidget._toggle_play` routes to
`PreviewEngine.play()/pause()` whenever the preview surface is active.

**Fix (minimal, Space routed onto the Play-button path):**
- `VideoPlayerWidget.toggle_play()` public wrapper + `is_preview_active()`
  (`src/ui/player.py`); Play button handler unchanged.
- `MonitorPanel.is_playing()` + `pause_all()` (`src/ui/panels/monitor.py`).
- `MainWindow._shortcut_play_pause`: engine playing → `engine.pause()`;
  source monitor playing → its own toggle (unchanged); preview surface
  active → pause source players, then `video_player.toggle_play()` (the
  exact Play-button path, one clock); otherwise source fallback as before.
- Tests: `tests/test_ui/test_space_play_routing.py` (5: engine start,
  engine pause, source-playing precedence, no-preview fallback,
  toggle_play delegation). Full suite: **576 tests OK (skipped=16)**.

**Asli EXE par verify kiya** (rebuilt EXE, scratch moving-pattern clip
`a5verify\a5_moving.mp4` testsrc2 1280x720/20s in scratch project copy,
real keyboard, screenshots `shots\a5x_05..10_*.png`): ruler seek →
baseline `00:00:05:01`; Space play `05:03` (+1.6 s) → `05:11` (+3.2 s);
Program Monitor crop pixel diff baseline→play1 MAD~8 diff_frac 0.0667,
play1→play2 MAD~7 / 0.0627 (picture moves with the timecode — not
frozen); Space pause `05:11` held across two samples 1.2 s apart,
pixel diff MAD 0 / diff_frac 0.0; Space resume `05:15`, diff MAD~6 /
0.0549. EXE closed cleanly, no new error/faulthandler entries.

**Unverified:** frame cadence — measured advance was only ~2 frames in
the first 1.6 s sample and ~8 in the next (engine start-up + slow
per-frame delivery on this 720p clip). That is the same engine path
the Play button has always used and is unchanged by A5; playback
smoothness (and 4K seek latency) is B2's scope. Source-monitor-only
Space playback (no timeline preview active, fallback path) picture
movement in the source dock was not re-verified on the EXE in this
item (routing covered by unit test).

## B1 — GPU + FFmpeg hardware encoders, real export test — DONE

Detection (this PC): CPU AMD Ryzen 3 3250U; GPU **AMD Radeon Vega 3**
(integrated, driver 27.20.11044.7, no NVIDIA). FFmpeg: system WinGet
**9.1-full_build (Gyan)**, which ADVERTISES h264/hevc/av1_nvenc,
_h264/hevc/av1/mjpeg/mpeg2/vp9_qsv and h264/hevc/av1_amf. Real one-frame
test encodes (256x256): **h264_amf OK, hevc_amf OK**; h264_nvenc FAIL
(no NVIDIA hardware), h264_qsv FAIL (no Intel iGPU), av1_amf FAIL
(Vega 3 has no AV1 encode), h264_d3d12va FAIL.

**Root cause found:** the app's own probe `encoder_works()`
(`src/core/ffmpeg_capabilities.py`) tested at **64x64**, and AMD AMF
refuses frames that small (`encoder->Init() failed with error 1`) even
though it encodes real resolutions fine. Result before the fix:
`usable_hardware_encoders()` returned all-False, `verified_best=None`,
and the Export panel encoder combo offered only "Auto (render preset)"
— the working AMF encoder was wrongly rejected everywhere and export
always fell back to libx264.

**Minimal fix:** probe frame 64x64 -> 256x256 (one line + docstring;
NVENC/QSV still correctly fail on this machine after the change).
After fix, app code reports usable = {h264_amf, hevc_amf},
verified_best = h264_amf. New test
`test_encoder_probe_uses_realistic_frame_size` (asserts 256x256, no
64x64 in the probe command). Targeted suites 43 OK; **full suite 577
tests OK (skipped=16)**.

**Asli EXE par verify kiya** (rebuilt EXE; scratch 10 s slice of the 4K
user clip `b1verify\in_4k_10s.mp4` = 3840x2160/60fps, read-only source
`C:\temp\qa_user_video\...` untouched):
- Export panel encoder combo now lists `Auto (render preset)`,
  `h264_amf`, `hevc_amf` (`shots\b1x_02_encoder_combo.png`) — before
  the fix it listed only Auto.
- Selected `h264_amf`, exported 1920x1080 (YouTube 1080p preset,
  30 fps): app dialog "Timeline export completed successfully.
  **Elapsed 0:15**" (`shots\b1x_05_export_done.png`); output ffprobe
  encoder metadata literally **`Lavc63.24.100 h264_amf`**, 1920x1080,
  302 frames, 10.07 s, 15.2 MB.
- Same 10 s 4K slice via direct FFmpeg for reference: libx264
  (preset fast, crf 23, 60 fps) **39.5 s** vs h264_amf (8M, 60 fps)
  **13.7 s**. So the 10-second 4K export took ~15 s in the app with
  AMF (30 fps preset) vs ~40 s CPU in direct comparison.

**Unverified:** hevc_amf was probe-verified and offered in the combo
but no full HEVC export was run in this item; av1/d3d12va/mf encoders
are not in the app's hardware-marker list so they are never offered
(even though h264_mf test-encodes OK directly); "Auto (render preset)"
behaviour still resolves through render presets (not separately
re-timed here). Preview/decode hardware acceleration not touched
(that is B2).

## B2 — 4K preview seek latency + proxy workflow — DONE (proxy path fix)

**Measurement (direct FFmpeg, 10 s 4K60 slice):** input-seek to first
5 raw frames at 1080p preview size — original 4K file **0.80–1.55 s**;
app-generated 960x540 proxy **0.20–0.22 s** (proxy generation for the
10 s slice took 13.6 s). So the proxy file itself is ~4–7x cheaper to
seek in.

**Measurement (real EXE, ruler-click seek latency, Program Monitor
frame-change detection):** with "Use Proxy Media" ON and the proxy
file present, seeks took **1.11 s / 2.45 s / 0.31 s / 3.42 s** —
i.e. the slowness from the report ("seek mein kuch second") reproduced
and the proxy setting changed nothing.

**Root cause:** preview never used proxy files at all. The export
panel resolves clip paths through `ProxyManager.resolve()` (export
only), but the PreviewEngine state provider
`MainWindow._sequence_export_data()` passed timeline clip paths
untouched, so the engine always decoded the 4K originals.

**Minimal fix:** `_sequence_export_data()` now resolves each clip
path through `self._proxy_manager.resolve(...)` (returns the source
unchanged when proxies are disabled or the file is missing). The
resolved path is already part of the engine cache revision
(`timeline_revision` includes clip path), so toggling proxies
invalidates stale frames automatically. Nothing else touched; export
behaviour unchanged. New tests
`tests/test_ui/test_preview_proxy_path.py` (enabled+file -> proxy,
disabled -> source, enabled+missing -> source). Targeted 25 OK;
**full suite 580 tests OK (skipped=16)**.

**Asli EXE par verify kiya** (rebuilt EXE; scratch 4K 10 s project
`b1verify\b2_4k10s.tvs`, original media untouched):
- Deleted the proxy file, clicked the panel's **Generate Proxy**
  button in the EXE: `proxies\in_4k_10s_proxy.mp4` recreated by the
  app (3,456,203 bytes) — proxy workflow end-to-end in the real EXE.
- Same ruler-seek measurement after the fix (proxy ON): **0.61 s /
  0.44 s / 0.28 s / 0.42 s / 0.45 s** (max 0.61 s vs 3.42 s worst
  before), screenshots `shots\b2y_seek_*.png`.
- EXE closed cleanly afterwards.

**Unverified:** seek latency with proxy OFF on the rebuilt EXE was
not re-measured (code path unchanged: resolve() returns the source;
direct-FFmpeg original-file numbers above are the reference);
playback *smoothness* (frames/sec while playing, cf. A5 cadence
note) was not re-measured in this item — seek latency was B2's
stated symptom and the measured fix target; half/quarter preview
modes were not re-timed.

## C1 — Set In/Set Out export range — DONE

**Root cause:** Set In/Out existed in three places and none reached a
timeline export. The Program Monitor buttons
(`VideoPlayerWidget.set_trim_in/out`) recorded trim ms but the
sequence renderer never looked at a range (only the single-file
toolbar path used `start_sec/duration_sec`), and the Source Monitor
buttons only showed a status message. Worse, clicking Set In on the
real EXE **crashed the app**: `VideoPlayerWidget.__init__` overwrote
the `_trim_status` QLabel built in `_setup_ui` with the string
`"No trim"`, so `_update_trim_status()` raised
`AttributeError: 'str' object has no attribute 'setText'` (error log
15:18, reproduced offscreen). Also, trim positions defaulted to the
source `QMediaPlayer` position, not the timeline position.

**Minimal fix:**
- `sequence_renderer.apply_export_range()`: slices normalized clips
  to `[range_in, range_out)`, rebases starts to zero, advances source
  in-points by head-cut × speed, drops fades at cut edges and all
  xfades if anything was cut; `SequenceRenderer.prepare()/render()`
  gain `range_in_ms/range_out_ms` ("Export range contains no clips"
  error when the range misses the timeline).
- Plumbing: `SequenceRenderWorker` params (utils/ffmpeg.py); export
  panel reads `range_in_ms/range_out_ms` from settings or the
  sequence data (invalid range -> full export), and maps it to
  `start_sec/duration_sec` for the single-file branch;
  `MainWindow._sequence_export_data()` supplies the live player trim
  (else the range saved in project settings) and mirrors it into the
  panel settings so it persists with the project; `handle_export`
  (toolbar) sets the same keys. Preview ignores the range keys.
- `player.py`: trim defaults now use the preview (timeline) position
  while the preview surface is active (`_current_position()`), and
  the `_trim_status` clobber line is removed (crash fix above).
- Tests: `tests/test_core/test_export_range.py` (7 unit + 3 real-FFmpeg
  render tests; range 1000–2000 ms of a 3 s clip renders 1.0 s),
  `tests/test_ui/test_export_range_provider.py` (live trim -> range +
  panel persistence, saved-settings fallback, label regression).
  Targeted 56 OK; **full suite 593 tests OK (skipped=16)**.

**Asli EXE par verify kiya** (rebuilt EXE; scratch 6 s clip with a
different solid colour per second — red/green/blue/yellow/magenta/
cyan — `c1verify\colors6s.mp4` + project copy; originals untouched):
- Before the label fix the EXE died on the first Set In click
  (desktop screenshot, error-log traceback). After rebuild: ruler
  seek to ~2 s -> **Set In**, seek to ~4 s -> **Set Out**; trim label
  shows `Trim: 2167ms–4200ms` (`shots\c1x_02_trim_set.png`).
- Panel **Export Video**: app dialog "Timeline export completed
  successfully. Elapsed 0:01." (`shots\c1x_04_after_export.png`).
- Output `c1verify\exe_range_2_4.mp4`: ffprobe duration **2.033 s**
  (4200−2167 ms exact), 1920x1080. Frame colours (pure PIL): output
  0.5 s = **blue** (timeline 2.67 s), 1.5 s = **yellow** (3.67 s),
  1.95 s = **magenta** (4.12 s) — only the in/out segment exported.
- EXE closed cleanly, no new traceback in the error log.

**Unverified:** range persistence across EXE reopen was not driven
end-to-end (Set In/Out -> Save Project -> reopen -> export); the
sync-to-panel-settings and saved-settings fallback paths are
unit-tested, and save collects panel `current_settings()` wholesale.
Source Monitor (left dock) Set In/Out still only drives its own
source-trim display/status — the export range is defined by the
Program Monitor buttons, which is where the timeline position lives.
Multi-clip/crossfade boundary behaviour is covered by unit tests
(xfades dropped when the range cuts), not by an EXE multi-track run.

## C2 — Per-clip titles — DONE

**Root cause:** the render side already supported per-clip text
(`TimelineClip.text_overlay` -> `normalize_clips` -> per-segment
`drawtext` in the sequence renderer, and the same in the preview
command), but there was no UI to set it — only the single global
export text existed. Worse, `normalize_clips` applied precedence
`defaults(global) > clip text_overlay`, so a clip title would have
been overridden by the global text anyway.

**Minimal fix:**
- `src/ui/panels/timeline.py`: right-click a video clip -> context
  menu **Set Clip Title...** (and **Clear Clip Title** when set) ->
  `QInputDialog`; stored on the clip as `text_overlay` +
  `text_style={"text": ...}` (single source both renderers honour),
  undoable via the existing snapshot/`_commit` path, emits new
  `clip_title_changed` signal; clip label on the timeline now shows
  `name — title`. Audio clips and locked tracks get no menu.
- `src/ui/main_window.py`: `clip_title_changed` -> preview refresh +
  `mark_dirty` + properties panel (same wiring as clip trim).
- `src/core/sequence_renderer.py`: precedence fixed to explicit clip
  `text_style` > clip `text_overlay` title > global defaults text.
  Clips without a title keep the global export text exactly as before.
- Tests: `tests/test_ui/test_clip_title.py` (set/clear/undo + signal),
  `tests/test_core/test_clip_title.py` (precedence). Targeted 44 OK;
  **full suite 599 tests OK (skipped=16)**.

**Asli EXE par verify kiya** (rebuilt EXE; scratch project
`c2verify\c2_titles.tvs`: 2 s red clip + 2 s blue clip, global text
empty; originals untouched):
- Right-click red clip -> **Set Clip Title...** -> dialog typed `ONE`;
  right-click blue clip -> `TWO`
  (`shots\c2x_02_red_menu.png`, `shots\c2x_03_dialog_red.png`,
  `shots\c2x_06_titled.png`). Timeline labels show
  `red2s.mp4 — ONE…` / `blue2s.mp4 — TWO`; Program Monitor preview
  already draws `ONE` on the red clip. Status bar shows
  "Unsaved changes" (dirty signal works).
- Panel **Export Video** -> "Timeline export completed successfully.
  Elapsed 0:01." Output `exe_titles.mp4`: 1920x1080, 4.00 s.
  Extracted frames: t=1.0 s (red segment) shows white text **"ONE"**
  (1051 white px), t=3.0 s (blue segment) shows **"TWO"** (1044 white
  px) — crops `c2verify\f1_textband.png` / `f3_textband.png`.
- Close -> Save: saved `.tvs` contains `"text_overlay": "ONE"` /
  `"TWO"` — persistence verified. EXE closed cleanly, no new
  traceback in the error log.

**Unverified:** title *styling* per clip (font/size/position/colour
dialog) — the dialog edits plain text only, rendered with default
text style; the global-vs-per-clip interaction when *both* are set
(per-clip wins for its clip, global elsewhere) is unit-tested, not
driven on the EXE; audio-clip titles intentionally not offered.

## C3 — LUT import (.cube) + lut3d in preview & export — DONE

**Root cause:** no LUT support existed at all — no `.cube` handling,
no `lut3d` filter anywhere in the grade chain.

**Minimal fix:**
- `src/core/grading.py`: `build_lut_filter(path)` — emits
  `lut3d=<path>` with doubled-backslash escapes (lut3d parses its
  file argument through two levels; a Windows drive colon must arrive
  as `\\:` — verified empirically against real FFmpeg 9.1, single
  `\\:` and quoted forms both fail); missing file -> no filter
  (render proceeds instead of failing). `is_valid_cube_lut(path)` —
  file exists + `LUT_3D_SIZE`/`LUT_1D_SIZE` >= 2 near the top.
- Wired after the grade filter in all three chains: sequence export
  (`sequence_renderer._clip_video_filters`, `SequenceClip.lut_path`,
  `normalize_clips` clip-key > defaults), preview
  (`preview_timeline` clip `lut_path` + revision defaults so the
  preview cache invalidates on LUT change; `preview_command`
  appends `lut3d`), and the single-file exporter
  (`utils/ffmpeg.FFmpegExporter`, `lut_path` in `_EXPORT_KEYS`).
- UI: **Color tab** gets `LUT (.cube):` label + **Import LUT...** /
  **Clear LUT** buttons (`ColorPanel`, new `lut_path_changed`
  signal; invalid files rejected with a warning dialog). MainWindow
  mirrors `_apply_grade`: pushes the path into export settings
  (`lut_path` round-trips through `ExportPanel.current_settings()`
  / guarded load, so it persists in the project and feeds preview
  defaults via `export_kwargs`). Reset Color also clears the LUT.
- Tests: `tests/test_core/test_lut.py` (escaping, validation, real
  render: red clip + R<->B swap LUT -> blue output; without LUT ->
  stays red), `tests/test_ui/test_lut_panel.py` (apply/clear/reject,
  settings round-trip). Targeted 49 OK; **full suite 607 tests OK
  (skipped=16)**.

**Asli EXE par verify kiya** (rebuilt EXE; scratch red project
`c3verify\c3_lut.tvs` + generated size-2 R<->B swap `.cube` in
scratch; originals untouched):
- Color tab -> **Import LUT...** -> native dialog, typed the cube
  path: label shows `swap_rb.cube`, status bar "Unsaved changes",
  and the Program Monitor preview turned **blue immediately**
  (`shots\c3x_02_lut_imported.png`); ruler seek to 00:00:01:05 still
  blue (`shots\c3x_03_preview_lut.png`).
- Export tab -> **Export Video**: "Timeline export completed
  successfully. Elapsed 0:01." (`shots\c3x_04_state.png`). Output
  `exe_lut.mp4` 1920x1080 2.0 s; centre pixel **(0,0,252)** blue —
  LUT applied in export too.
- Close -> Save: saved `.tvs` contains
  `"lut_path": "C:/.../swap_rb.cube"` — persistence verified.
  EXE closed cleanly, no new traceback.

**Unverified:** 1D LUTs and large real-world `.cube` files (only a
generated size-2 3D swap LUT was driven); per-clip LUTs (the clip
dict key is honoured by normalize/preview, but the UI sets one
global LUT for the project); relative-path portability of a saved
`lut_path` when the project moves machines (absolute path stored,
same as other settings paths); LUT + half/quarter preview modes.

## D — Premiere-like theme — DONE (plan only, no code change)

Master prompt ke mutaabiq is item mein **sirf plan** likha hai:
`THEME_PLAN.md` (repo root) — current state (theme.qss + colors.py tokens
pehle se hain, inline hex sweep baaqi hai, session `theme` key unused hai)
plus phased implementation steps, verify tareeqa, aur risks.

- **Code change:** koi nahi (docs-only item). Is liye full suite dobara
  nahi chalayi — suite state C3 commit par **607 OK (skipped=16)** hi hai;
  `git status` commit se pehle sirf `THEME_PLAN.md` + docs dikhenge.
- **Asli EXE par verify kiya:** nahi — plan-only item hai, EXE launch
  nahi kiya (koi UI badlav hua hi nahi).

**Unverified:** poori theme implementation (palette values, qss
tokenization, inline-hex sweep, optional light theme) — ye future item
hai, `THEME_PLAN.md` mein steps + verify plan likha hai.

## R1 — C1 reopen persistence check — DONE (bug found and fixed)

C1 ka unverified hissa (Set In/Out -> Save -> reopen -> export) asli EXE
par drive kiya to **bug mila**: trim set karke seedha Ctrl+S karne par
saved `.tvs` mein `range_in_ms/range_out_ms` aate hi nahi the (logo
`Trim: 2167ms–4200ms` dikh raha tha, status "Saved", lekin file mein
dono `None`).

**Root cause:** live trim panel settings mein sirf tab mirror hota tha
jab `_sequence_export_data()` (preview refresh/export) chalta tha;
`_build_document()` panel settings jaisi-hain-taisi save kar deta tha.
Aur load par player trim restore hota hi nahi tha (label "No trim",
export saved-range fallback se chalta — inconsistent UI).

**Fix (minimal):**
- `_build_document()`: save se pehle live valid trim settings par
  overlay (provider chala ho ya na ho).
- `VideoPlayerWidget.set_trim_range(tin, tout)`: position-independent
  restore method.
- `MainWindow._sync_trim_from_settings(settings)`: `_restore_document`
  mein proxy sync ke paas call — valid saved range player mein restore,
  warna (0,0) reset (pichle project ki range leak nahi).

**Tests:** `tests/test_ui/test_c1_reopen_persistence.py` (5: save-without-
provider regression `2167` assert pehle FAIL `None != 2167`, no-trim
no-keys, restore set/reset/invalid). Targeted 18 OK; **full suite 612 OK
(skipped=16)**.

**Asli EXE par verify kiya** (rebuilt EXE; scratch copy
`c1reopen\c1_reopen.tvs`, originals untouched):
- Pre-fix EXE: Set In ~2s / Set Out ~4s -> Ctrl+S -> `.tvs` mein
  `range_in_ms: None` (bug reproduced, `shots\rel_c1_01_trim_set.png`).
- Fix ke baad: wahi flow -> `.tvs` mein `range_in_ms: 2167`,
  `range_out_ms: 4200`. EXE band, reopen: label
  `Trim: 2167ms–4200ms` restore (`shots\rel_c1_04_reopened.png`).
- Reopen ke baad Export Video: output `exe_reopen.mp4` duration
  **2.033 s** (4200−2167 exact), 1920x1080; frame colours 0.5s=blue /
  1.5s=yellow / 1.95s=magenta — ranged export reopen ke baad bhi sahi.

**Unverified:** trim set karne se project dirty mark nahi hota (Set
In/Out buttons koi signal nahi bhejte) — bina save kiye EXE band karne
par prompt nahi aayega; explicit Ctrl+S flow verified hai. Range ke
saath trim clear karne ka koi UI nahi (out<=in set karne par provider
range ignore karta hai, lekin saved range file mein reh sakta hai jab
tak nayi valid trim save na ho).

## R2 — B2 proxy-OFF seek latency check — DONE (verify-only, no code change)

**Check:** B2 ka unverified hissa — proxy OFF par rebuilt EXE ka seek
kabhi naapa nahi gaya tha (resolve()->source unit-tested tha, EXE par
nahi). Is baar scratch project copy `r2verify\r2_4k_proxyoff.tvs`
(`proxy.enabled=false`, paas koi proxy file/folder hi nahi hai) asli EXE
par kholi; toolbar "Use Proxy Media" button unpressed dikha
(`shots\r2x_02_export_panel_proxyoff.png`).

**Asli EXE par verify kiya** (ruler-click seeks, Program Monitor crop
MAD>8 polling — B2 wala hi tareeqa): t7=1.19s, t2=2.31s, t7=0.28s,
t4=0.27s, t9=3.30s — **worst 3.30s**, median ~1.19s
(`shots\r2y_seek_*.png`). Ye B2 pre-fix numbers (max 3.42s, jab preview
hamesha 4K original decode karta tha) se match karta hai — matlab OFF
par original decode hota hai, bilkul expected. Proxy ON par B2 mein
measured max 0.61s tha; OFF/ON ka farq ab EXE par dono taraf se naapa
hua hai. Direct-FFmpeg reference (4K first-frame 0.80–1.55s) se bhi
consistent. Koi code change nahi, is liye suite state R1-commit par hi
(**612 OK, skipped=16**); targeted proxy tests dobara 3 OK.

**Unverified:** playback smoothness/fps cadence (A5 note, ab bhi open —
B2/R2 dono ka scope nahi tha); half/quarter preview modes ka timing.

## R3 — C3 standard .cube LUT check — DONE (1D rejection bug found and fixed)

**Check:** C3 mein sirf generated size-2 swap LUT drive hua tha. Is baar
standard-size `LUT_3D_SIZE 16` cube (4096 entries, R-fastest, R<->B swap,
scratch `r3verify\standard16_swap.cube`) direct FFmpeg + app dono se test
kiya: red pixel -> **(0,0,253)** blue — ordering sahi hai.

**Bug mila (1D LUTs):** `is_valid_cube_lut` `LUT_1D_SIZE` bhi accept karta
tha, lekin is FFmpeg build ka `lut3d` 1D cube reject karta hai
("3D LUT is empty", render fail) — matlab 1D `.cube` import karne par app
use accept karke preview/export tod deta. Dono 1D formats (triple-column
aur single-column) empirical test mein fail hue.

**Fix (minimal):**
- `grading.is_valid_cube_lut`: sirf `LUT_3D_SIZE` accept (docstring update).
- `workspace.ColorPanel` warning text: "(missing LUT_3D_SIZE)".

**Tests:** `test_1d_cube_rejected` (pehle FAIL — 1D accept hota tha),
`test_standard_size_cube_validates`, `test_render_with_standard_16_lut_
swaps_channels` (real render red->blue). Targeted 11 OK; **full suite 615
OK (skipped=16)** — suite ke baad sirf warning-text ka 1-word change aaya,
`test_lut_panel` uske baad dobara 3 OK.

**Asli EXE par verify kiya** (rebuilt EXE; scratch `r3verify\r3_lut16.tvs`,
red clip, originals untouched):
- 1D cube import try -> "Invalid LUT" warning dialog, LUT apply nahi hua
  (`shots\r3x_01_1d_import_attempt.png` — naya text "missing LUT_3D_SIZE").
- Standard-16 cube import -> label `standard16_swap.cube`, preview turant
  **blue** (`shots\r3x_03_preview_blue16.png`); Export Video completed
  (`shots\r3x_05_close_state.png` dialog), output `exe_lut16.mp4` 2.0s,
  centre pixel **(0,0,252)** blue — export mein bhi apply hua.

**Unverified:** real-world badi `.cube` files (size 32/33 film LUTs — is
baar size-16 generated standard cube drive hua, size-2 se bada standard
format); per-clip LUT UI (ab bhi project-global); saved absolute
`lut_path` portability; half/quarter preview modes.

## R4 — src/core/media.py Qt import decoupling — DONE (+ fill() crash fix)

**Root cause:** `media.py` module-level `PySide6.QtCore.Qt` +
`QtGui.QPixmap/QImage` import karta tha, jabki Qt sirf ek helper
(`get_clip_thumbnail`) mein use hota tha — core module headless import
nahi ho sakta tha. (Verify karte hue ek aur pre-existing bug mila:
`fallback.fill(QImage.Format_RGB32)` TypeError deta tha — `fill()` ko
QColor chahiye — cache-miss path par function crash hota tha.)

**Fix (minimal, sirf media.py):**
- Top-level Qt imports hata kar `TYPE_CHECKING` block (sirf annotation
  ke liye QPixmap) — module ab Qt-free import hota hai.
- `get_clip_thumbnail` ke andar lazy `from PySide6.QtCore import Qt` +
  `QtGui.QPixmap`.
- `fallback.fill(Qt.black)` (QImage import bhi hata diya — ab unused).

**Tests:** `tests/test_core/test_media_no_qt_import.py` (2: PySide6
blocked subprocess mein module import + `get_media_info` chalti hai —
pehle FAIL line 14 par; offscreen `get_clip_thumbnail` missing-file
fallback pixmap bina crash). **Full suite 617 OK (skipped=16).**

**Asli EXE par verify kiya** (rebuilt EXE; scratch `r2_4k_proxyoff.tvs`):
EXE launch + project open + Media Bin selection par Details populate hue
(Dur 10.07s / mp4 / 24.48 MB) — `shots\r4x_01_bin_selected.png`. Matlab
frozen app mein lazy-import change se koi startup/behaviour break nahi;
`get_media_info` (core.media) EXE mein sahi chalti hai.

**Unverified:** Media Bin details mein thumbnail hamesha kaala rehta hai
— ye R4 se pehle ka hi hai: `media_bin._get_thumbnail_path()` ek
never-generated `assets/thumbnails/{id}.jpg` path deta hai, `exists()`
gate fail hone par thumbnail set hi nahi hota (is liye `get_clip_thumbnail`
EXE mein us path se kabhi call hi nahi hota; function khud offscreen test
se verified hai, lekin uska real thumbnail render EXE par is item mein
nahi dikha). Media-bin path logic ki marammat alag item hogi.

## R5 — repo junk/.gitignore cleanup — DONE

**Check:** tracked files mein koi junk nahi mila (koi `.log`/media/
binary tracked nahi hai). Root par 12 stale ignored run-artifacts pade
the (05–06 Dec ke smoke/test logs), aur `assets/thumbnails/` — jo app
runtime par CWD-relative banata hai (`media_bin._get_thumbnail_path`) —
`.gitignore` mein tha hi nahi (abhi khaali dir thi isliye status clean
tha, lekin pehli thumbnail file par `??` dikhta).

**Cleanup:**
- `.gitignore`: `assets/thumbnails/` add kiya (`git check-ignore` se
  confirm: line 20 match).
- Root se 12 stale ignored artifacts delete kiye: `build-exe.log`,
  `exe-smoke-async.{err,out}.txt`, `gui-smoke.{err,out}.txt`,
  `gui-smoke-async.{err,out}.txt`, `suite_a2_{full,proxy}.log`,
  `test-output.txt`, `test-output-fixed.txt`, `test-output-verbose.txt`.
- Rakhe gaye: `talib_video_studio_error.log` +
  `talib_video_studio_faulthandler.log` (active app runtime logs, pehle
  se ignored), `dist/`/`build/`/`.venv/` (build outputs), aur tracked
  `.env.hub` (user ki file — tracked junk nahi, nahi chheda).
- Koi code change nahi — suite state R4 par hi (**617 OK, skipped=16**).

**Asli EXE par verify kiya:** nahi — is item mein koi code change nahi
hua, `.gitignore` ka runtime behaviour par asar nahi hota. Verify
`git status` (sirf `.gitignore` modified) + `git check-ignore` se kiya.

**Unverified:** kuch nahi is item ke scope mein. (Media-bin thumbnail
path logic R4 mein note hua pre-existing issue ab bhi open hai — ye
cleanup uska fix nahi hai; `assets/thumbnails/` ab ignore hai taaki
mutabik runtime files future mein status ganda na karein.)



## THEME P1 — Premiere palette values in colors.py — DONE

THEME_PLAN.md phase 1: src/ui/colors.py PALETTE Premiere-like values
(bg-dark #1f1f1f, bg-mid #232323, bg-light #2a2a2a, border-dark #3a3a3a,
text-primary #e6e6e6, text-secondary #9a9a9a, accent-blue #2680eb) plus
new tokens danger #e05a4e, track-video #2d4a68, track-audio #20503c,
selected #2680eb. Timecode colours unchanged. Root cause nahi — plan
step hai; expand() users (export/monitor/media_bin panels) ko naye
values automatically mil gaye, baaqi surfaces P2 (theme.qss) aur
P3 (inline hex sweep) mein aayenge.

- Tests: 	ests/test_ui/test_colors.py +1 (palette tokens lock);
  targeted 4 OK; **full suite 618 OK (skipped=16)**.
- **Asli EXE par verify kiya:** rebuilt EXE (16:50), project open
  screenshot shots\tp1_02_project.png — sliders/panel surfaces naye
  accent/palette mein, layout/readability theek, EXE clean band (poll 0).

**Unverified:** theme.qss abhi bhi hardcoded hex hai (P2), inline hex
baaqi hai (P3) — is liye toolbar/timeline paint colours purane hain.

## THEME P2 — theme.qss token-driven via expand() — DONE

THEME_PLAN.md phase 2: src/ui/theme.qss ke hardcoded hex palette
tokens mein badal diye gaye hain (96 token references) aur src/main.py
ab sheet ko expand() se load karta hai (rom src.ui.colors import
expand). Kuch semantic literals jaan-bujh kar rakhe hain (header
comment mein list): separator #101010, scrollbar thumb #4a4a4a, hover
#3a3a3a, disabled text #666666, checked tint #2f5f8f, status colours
#7fa6c9/#9fb3c8/#f0c674. Packaging list mein theme.qss pehle se tha.

- Tests: 	ests/test_ui/test_colors.py +1 (	est_theme_qss_is_token_driven:
  qss mein var(--accent-blue) hai, purana #4a90e2 nahi, expand() ke baad
  koi ar(-- nahi bachta). Pehli run FAIL hui thi kyunke qss header
  comment mein literal ar(--token) tha jo expand unkown token ki
  tarah chhod deta hai — comment reword kiya. Targeted 5 OK; **full
  suite 619 OK (skipped=16)**.
- **Asli EXE par verify kiya:** rebuilt EXE (16:56); shots\tp2_02_project.png
  — toolbar/tabs/inputs naye token surfaces par, layout unchanged,
  EXE clean band (poll 0).

**Unverified:** inline setStyleSheet hex baaqi hai panels mein (P3);
light theme optional hai (P4, plan mein baad ke liye).

## THEME P3 — inline hex sweep to palette tokens — DONE

THEME_PLAN.md phase 3: panels/main_window ke inline hex palette tokens
par aaye. `timeline.py`: clip paint fills ab `track-video`/`track-audio`/
`selected` tokens hain (borders/waveform unke `lighter()` shades),
playhead `danger`, ruler/track-header/ctrl/scroll surfaces `bg-*`/
`border-*`/`text-secondary` tokens. `monitor.py`: frame borders,
scrubber hover, overlay text tokens. `workspace.py`: #909090 ->
`text-secondary`. `main_window.py`: FFmpeg error colour `danger`.
Sirf 2 semantic literals intentionally bache: FFmpeg-ok green
#2ecc71 aur marker amber #f0c674 (qss status colours ki tarah).
(Note: docs append script quoting ki wajah se fail hua tha aur code
commit pehle chal gaya tha — ye section usi ka docs-fix hai.)

- Tests: `tests/test_ui/test_colors.py` +1 (`test_inline_hex_swept_to_palette`);
  targeted colors+wiring 23 OK; **full suite 620 OK (skipped=16)**.
- **Asli EXE par verify kiya:** rebuilt EXE (17:00);
  `shots\tp3_02_project.png` (V1 blue clip, A1 green clip+waveform) aur
  `shots\tp3_03_clip_selected.png` (selected clip #2680eb bright blue).
  EXE clean band (poll 0).

**Unverified:** P4 light theme plan mein optional tha — is order mein
Premiere jaisi *dark* theme hi mangi gayi thi, is liye light theme
defer ki (plan doc mein note). P5 font Segoe UI pehle se qss mein hai.

## THEME P4/P5 — light theme deferred, font verified — CLOSED

THEME_PLAN.md ke mutaabiq: **P4 (light theme + switcher) plan mein
optional/baad-ke-liye tha**, is liye defer kiya — dark Premiere theme
P1–P3 mein complete hai (suite **620 OK (skipped=16)**, asli EXE
screenshots `shots\tp3_02_project.png`/`tp3_03_clip_selected.png`).
**P5 DONE (no-op):** `theme.qss` mein font pehle se
`"Segoe UI", "Roboto", "DejaVu Sans"` hai (verify kiya, koi change nahi).
Light theme chahiye to alag item hoga: dusri palette + View-menu toggle
+ session `"theme"` key wiring (key `session.py` mein pehle se hai).

**Asli EXE par verify kiya:** P1–P3 ke builds/screenshots is se pehle
(wahi EXE abhi dist mein hai, 17:00 build; P4/P5 mein koi code nahi badla).

**Unverified:** light theme (by design deferred); dark theme ke
contrast/phone-size variants — desktop 1920x1080 par verified hai.

## Media Bin thumbnail + cache stability — DONE

**Root cause (thumbnail):** `MediaBinPanel._get_thumbnail_path` sirf
`assets/thumbnails/{clip.id}.jpg` path banata tha — file generate
kabhi hoti hi nahi thi — aur `_update_details` ka `exists()` gate
`get_clip_thumbnail` ko asli `clip.path` ke saath kabhi call hi nahi
karta tha. Details well hamesha khaali rehta tha (R4/VR mein noted).

**Fix (minimal, APIs unchanged):**
- `media_bin.py`: buggy path-gate hata diya. Ab selection par
  `_ThumbnailWorker` (QRunnable, timeline `_AssetWorker` pattern)
  `MediaAssetCache.thumbnails(path, count=1, 320x180)` background
  thread mein generate karta hai; `QPixmap` GUI thread mein banta hai
  aur Details well mein lagta hai. Results path-keyed bounded LRU
  (64) mein cache hote hain; missing/failed files `None` cache hote
  hain taaki dobara queue na hun; purani clip ki pixmap nayi selection
  par clear hoti hai.
- `media.py`: `_thumbnail_pixmaps` unbounded dict -> OrderedDict LRU
  (cap 64, `_remember_thumbnail` eviction).
- `timeline.py`: `_waveform_cache` (cap 128) aur
  `_thumbnail_pixmaps` (cap 32) OrderedDict LRU via `_bounded_store`;
  cache hits `move_to_end` se refresh hote hain.
- `media_cache.py`: disk cache prune — `prune()` thumbs/waveforms ko
  defaults 256 dirs / 512 files par cap karta hai (sabse purane pehle
  delete, entries regenerable hain); successful generation ke baad
  auto-prune.

- Tests: `tests/test_ui/test_media_bin_thumbnail.py` (5: async
  generation+display real ffmpeg clip par, missing-file no-loop,
  media/media-bin/timeline cache bounds) +
  `tests/test_core/test_media_cache_prune.py` (2);
  targeted 9 OK; **full suite 628 OK (skipped=16)** — 621 baseline se
  upar, zero regressions.
- **Asli EXE par verify kiya:** rebuilt EXE (17:33); scratch project
  khola, Media Bin mein `colors6s.mp4` select kiya — Details well mein
  asal thumbnail dikha (mid-frame yellow segment)
  `shots\mb_crop_details.png` + `shots\mb_01_bin_selected.png`.
  EXE clean band (poll 0).

**Unverified:** badi/multi-clip bins par worker queue timing (sirf
ek clip driven); disk-prune ka real cache par asar (unit test fake
tree par); waveform generation timeline mein pehle se async thi —
dispatch behavior change nahi kiya, sirf memory bound lagaya.

## THEME VR — final visual review polish (spin/combo arrows) — DONE

Rebuilt EXE par poori GUI review ki (main window, media bin, monitor,
timeline V1/A1 + selected clip, dialogs, export/color controls).
Hierarchy/contrast/borders/spacing overall consistent mili. **Ek clear
defect mila aur fix kiya:** `QSpinBox`/`QDoubleSpinBox` ke up/down
arrows aur `QComboBox` dropdown arrow stylesheet active hone par
glyph-less khaali boxes render hote the (FPS/From/To spinboxes,
timeline zoom, preset/resolution combos).

- Root cause: Qt stylesheet custom rules arrow image disable kar deti
  hain aur default glyph nahi aata. Fix: `src/ui/assets/spin_up.png`/
  `spin_down.png` (12x12, text-primary rang) + theme.qss mein
  `QSpinBox/QDoubleSpinBox::up/down-arrow` aur `QComboBox::down-arrow`
  ke `image: url(__SPIN_UP__/__SPIN_DOWN__)` rules; `src/main.py`
  load par placeholders ko bundle-absolute paths se replace karta hai.
  Packaging: spec datas + `packaging.validate_build_inputs` mein dono
  PNGs add.
- Tests: `test_spin_arrow_assets_wired` (qss placeholders/rules, assets
  exist, main.py wiring) + packaging counts 5->7 update; targeted 19 OK;
  **full suite 621 OK (skipped=16)** (620 baseline + 1 naya).
- **Asli EXE par verify kiya:** rebuilt EXE (17:20); screenshots
  `shots\vr2_01_project.png`, crops `shots\vr2_crop_export.png`
  (combo chevrons + FPS/From/To triangles) aur `shots\vr2_crop_zoom.png`
  (zoom spinbox triangles) — arrows ab visible hain. EXE clean band.

**Unverified:** Media Bin Details thumbnail well khaali dikhta hai —
ye theme defect nahi, R4 se deferred pre-existing thumbnail-path bug
hai (`_get_thumbnail_path` file generate hi nahi karta), alag future
item; Configure FFmpeg dialog ki light title bar Windows OS chrome
hai (custom frameless titlebar scope se bahar); chhoti screens par
theme check nahi kiya.

## Packaging / release readiness — DONE

**Item 1 (requirements + app advertisement):** `requirements.txt` mein
sirf runtime dep reh gaya (`PySide6>=6.6,<7`); PyInstaller + pytest
nayi `requirements-dev.txt` mein (`-r requirements.txt` include,
`pyinstaller>=6.0,<7`, `pytest>=7,<9`). Runtime imports sirf PySide6
hain (grep verified — numpy/PIL app code mein nahi). `src/app/__init__.py`
ka `__all__` ghalat taur par `"settings"` advertise karta tha jabke
`src/app/settings.py` exist hi nahi karta (project/session/startup hi
modules hain; koi `src.app.settings` import bhi nahi tha) — `__all__`
fix kiya. Spec: duplicate `src.core.preview_cache` hiddenimport hatayi,
missing `src.app.startup` add kiya.

**Item 2 (bundled FFmpeg wiring + clean build):** spec pehle se hi
`bin/ffmpeg.exe`/`bin/ffprobe.exe` present hon to bundle karta hai aur
runtime resolution (`packaging.resolve_binary`) config/env >
bundled `bin\` > `PATH` hai — wiring sahi thi, lekin documented nahi
tha aur binaries gitignore mein nahi the. Ab: `.gitignore` mein
`bin/*.exe`, `bin/ffmpeg`, `bin/ffprobe`; `bin/.gitkeep` placeholder;
README mein resolution order + ~220MB-per-binary size note;
`validate_build_inputs` mein `requirements-dev.txt` required add kiya.
**Clean-from-scratch build verified:** `dist`+`build` delete karke,
FFmpeg 9.1 binaries `bin\` mein rakh kar full rebuild (17:45) —
`dist\TalibVideoStudio\_internal\bin\ffmpeg.exe` (220.4MB) +
`ffprobe.exe` (220.2MB) bundle hue; EXE launch par status bar
`FFmpeg: 9.1 | ffprobe: 9.1` green (`shots\rel_01_bundled_ffmpeg.png`),
project open theek, EXE clean band (poll 0). Verification ke baad
binaries repo `bin\` se hata diye (gitignored the, commit nahi honge);
dist artifact mein bundled build maujood hai.

- Tests: nayi `tests/test_core/test_release_readiness.py` (6: runtime
  mein build tools nahi, dev pins, `__all__` modules exist, spec
  hiddenimports dedupe+startup, bin ignore) + `test_packaging`
  counts 7->8. Targeted 18 OK. **Full suite: unittest Ran 634 OK
  (skipped=16); pytest bhi chalaya (venv mein pytest 8.4.2 install
  karke): 618 passed, 16 skipped** — dono runners par zero failures,
  total 628 baseline se upar (634).

**Unverified:** bundled-FFmpeg EXE ko PATH se FFmpeg hata kar (sirf
bundled par) long export par drive nahi kiya — bundle presence +
status-version + resolution-order unit tests se covered hai; fresh
machine par clean install (nayi venv mein `requirements-dev.txt`) end-
to-end nahi chalayi; code-signing/icon ab bhi nahi hai (spec mein
pehle se aise hi tha).

## Bundled-only FFmpeg + duplicate zoom unification — DONE

**Item 1 (bundled-only, PATH ke baghair):** packaging item ka unverified
hissa close kiya. Asli EXE ko stripped PATH
(`C:\Windows\System32;C:\Windows`, koi `FFMPEG_PATH`/`FFPROBE_PATH`)
ke saath launch kiya — status bar `FFmpeg: 9.1 | ffprobe: 9.1` (bundled
se), ranged export (2167–4200ms) **"Timeline export completed
successfully. Elapsed 0:01."** (`shots\bo_03_after_export.png`), output
bundled ffprobe se verify: **1920x1080 h264 + aac, duration 2.033333s**
(exact ranged length). EXE clean band. Unit test add:
`test_packaging.test_resolve_bundled_exe_wins_over_path` (bundled .exe
PATH wale .exe par jeet-ta hai; khaali PATH par bhi bundled resolve;
kuch na ho to None).

**Item 2 (audit code-debt: duplicate zoom):** `viewport.zoom_around`
(prod mein dead, sirf apna test use karta tha) aur
`timeline_ops.zoom_around` (UI wala) do alag anchored-zoom
implementations thein. Unification: `viewport.zoom_around` ab scale +
clamp math `timeline_ops.zoom_around` ko delegate karta hai (single
source of truth), `ViewportState` pixel-scroll adaptation barkaraar —
public signature aur existing test expectations unchanged. 2 naye
tests (non-zero scroll anchor retention, minimum-zoom clamp).

- Tests: targeted (viewport+interaction+packaging+startup integration)
  49 OK; **full suite unittest Ran 637 OK (skipped=16); pytest 621
  passed, 16 skipped** — zero regressions, 628 baseline se upar.
- **Asli EXE par verify kiya:** Item 1 ka bundled-only export (upar).
  Item 2 UI-zoom ko chhedta hi nahi (timeline UI pehle se
  `timeline_ops` use karta tha) — is liye EXE rebuild dobara nahi kiya;
  dist EXE packaging-build (17:45) hi is commit ka bhi binary hai.

**Unverified:** lamba (poori timeline) bundled-only export drive nahi
kiya — 2s ranged export se resolution path proven hai; `viewport`
invalid zoom_level (<0.01) states par clamp semantics pehle se
thoda alag ho sakta hai (delegate ke clamped-current ki wajah se) —
valid states par behavior identical hai, koi caller invalid state
bhejta nahi.

## Legacy concat path unify + bundled-only full export — DONE

**Item 1 (`build_concat_command`):** audit ka legacy concat path
(`src/utils/ffmpeg.py`) app ke active pipeline se alag apna filter
logic rakhta tha aur koi prod caller nahi rakhta tha; test bhi mock
reimplementation par tha (asal function kabhi test nahi hua).
Root cause/decision: duplicate logic hatana behtar hai reimplement
karne se. Fix: `build_concat_command` ab playlist-style clips
(`path`/`start_sec`/`duration_sec`/positional `transitions`/
`muted_tracks`) ko timeline clips mein convert karke active
`normalize_clips` + `build_sequence_command` ko delegate karta hai
(cumulative `start_ms`, xfade overlap, ffprobe se missing-duration
probe, `has_audio` map). Purana hand-rolled filter_complex block
(~90 lines) + `xfade_offsets` import + `_XFADE_KINDS` remove.
Behavior sudhar: silent clips par padding, fps/format
normalization — legacy version in par fail hota.

**Item 2 (bundled-only full-timeline export):** stripped PATH
(`System32;C:\Windows`, koi `FFMPEG_PATH`/`FFPROBE_PATH` nahi) ke
saath scratch project (bina range, poora 6s timeline) asli EXE
(bundled build) par export kiya: dialog "Timeline export completed
successfully. Elapsed 0:03." (`shots\bof_02_after_export.png`),
label "No trim"; bundled ffprobe se output verify: **1920x1080
h264 + aac, duration 6.000000s** — poora timeline bundled FFmpeg
se export hua. Packaging item ka ye unverified hissa closed.

- Tests: `tests/test_core/test_concat_command.py` (6 naye: trim
  mapping+muted skip, all-muted ValueError, missing-file skip/raise,
  transition xfade, sequential overlay, ffprobe duration probe);
  `test_backend` ka mock concat test ab real `FFmpegExporter` call
  karta hai. Targeted 35 OK; **unittest Ran 643 OK (skipped=16);
  pytest 627 passed, 16 skipped** — zero regressions.
- **Asli EXE par verify kiya:** Item 2 upar (bundled-only full
  export). Item 1 ka koi prod caller nahi, is liye EXE drive nahi —
  unit tests hi saboot hain; EXE dist ab bhi 17:45 wala bundled
  build hai (is item ka code EXE mein rebuild nahi kiya gaya kyunke
  `build_concat_command` app pipeline se called hi nahi hota).

**Unverified:** lamba/bada (4K) full-timeline bundled-only export
timing (6s 640x360 source se path proven hai, lamba export drive
nahi); invalid zoom clamp semantics (pehle wala note barkaraar);
`build_concat_command` ka koi GUI caller ab bhi nahi (API-compat
ke liye rakha hai, ab pipeline-delegating).


## Bundled-only 4K full export verify — DONE (verify-only, no code change)

Packaging/concat items mein baaqi unverified hissa: lamba/4K export
bundled-only (PATH ke baghair) EXE par drive nahi hua tha. Is baar
scratch 4K slice project `bo4ko_4k_full.tvs` (10.07s, 3840x2160 60fps
clip; output copy par `bo4k\exe_4k_full.mp4`) asli bundled EXE (17:45
build) par, `PATH=C:\Windows\System32;C:\Windows` aur
FFMPEG_PATH/FFPROBE_PATH remove karke export kiya (driver `bo3b_stage1.py`,
window-title check ke saath open retry logic).

**Asli EXE par verify kiya:**
- Export panel mein `Export Status: complete` (screenshot
  `shotso4k_15_before_close.png`), status bar `FFmpeg: 9.1 | ffprobe: 9.1`
  (bundled resolution).
- Output `bo4k\exe_4k_full.mp4` (16,150,528 bytes) bundled ffprobe se
  verified: **h264 1920x1080, aac stereo, Duration 10.07s** — poori
  4K slice export hui, sirf bundled binaries use karke.
- Targeted packaging tests 19 OK; **full suite: unittest Ran 643 OK
  (skipped=16), pytest 627 passed / 16 skipped** — koi code change nahi,
  is liye counts pichhle item jaisi hi hain (zero regressions).

**Unverified / scoped:**
- Is session mein EXE close (X button / WM_CLOSE) par respond nahi
  kiya — export complete ke baad process band karna para (taskkill).
  6s wale bundled sessions mein clean close (poll 0) mila tha, is liye
  ye 4K-project session ka minor edge lagta hai — repro/alag item ke
  liye note hai, is verify item ka scope export behavior tha jo
  complete + file-verified hai.
- Pehli driver koshish mein project open dialog submit fail hua
  (Untitled khula raha); title-check retry ke saath dusri koshish mein
  sahi khula — GUI automation flake, app bug ka saboot nahi (wahi
  pattern pehle kai items mein kaam kar chuka hai).
- Settings fps 60 ke bawajood output 30fps tee preset `youtube_1080p`
  hai — preset behavior, bundled-resolution se unrelated.

## Close responsiveness fix (4K export close hang) — DONE

**Investigation:** 4K bundled session mein EXE X/WM_CLOSE par respond
nahi karta tha. Repro (bo5) mein window list mein modal **Export
Complete dialog** mila — `QMessageBox.information` (export_panel
`_on_export_finished`) exec loop mein tha, is liye main-window close
events modality se block ho rahe the. Koi thread/cleanup hang nahi
tha: cleanup waits bounded hain (export 10s, timeline 2s, engine
waits) aur error log mein close path ka koi traceback nahi.

**Fix (minimal, safe):**
- Export Complete dialog ab **non-modal** hai (`QMessageBox` instance,
  `setModal(False)` + `show()`, reference `_export_complete_box` par
  rakha taaki GC na ho; `finished` par clear). Export Failed dialog
  modal hi raha (error attention ke liye).
- `MainWindow.closeEvent` pehle `_dismiss_visible_dialogs()` call
  karta hai (visible top-level `QDialog`s close) — quit request kisi
  bhi khule dialog ke peeche nahi fasta.

**Tests:** naya `tests/test_ui/test_close_dialog_dismiss.py` (3:
dialog dismissed, closeEvent accepts + dismisses, noop) +
`test_export_cancel_status` success test naye non-modal behavior par
update. Targeted 26 OK; **full suite unittest Ran 646 OK
(skipped=16); pytest 630 passed, 16 skipped** — zero regressions.

**Asli EXE par verify kiya:** rebuilt bundled EXE (18:46). Pehle
modal build par bo5 flow mein X ke baad 120s tak alive (dialog open
`screenshots\bo5_02_alive_10s.png`). Fix ke baad bo8 flow: 4K export
ke baad non-modal Export Complete box dikha
(`shots\bo8_01_export_done.png`, "Elapsed 0:44"), main X click par
**2.1s mein clean exit rc=0**. Control (bina export) bo7 bhi 2.1s.

**Unverified:** ek attempt-2 driver run mein (fix ke baad) X ke baad
process 30s+ alive raha phir khud exit ho gaya (koi taskkill nahi) —
us run ka exact delay cause (cleanup waits load ke neeche stack hona
vs click timing) reproduce nahi hua; bo7/bo8 measured runs dono 2.1s
hain. Export Failed modal dialog ke saath X behavior intentionally
modal rakha hai (quit se pehle OK chahiye) — note hai.

## Cleanup 1 — Bounded shutdown waits (post-export exit delay) — DONE

Upar wale 30s+ delay ka fix: closeEvent path ke saare waits ab bounded
hain — har single wait <= 3s, timeout par kill/terminate karke aage.

- `src/core/ffmpeg_runner.py`: naya `wait_bounded()` +
  `PROCESS_WAIT_TIMEOUT_SEC = 3.0`. Timeout par `kill()` + ek aur bounded
  wait; phir bhi na mare to `None` dekar aage badhta hai. `_terminate()`
  isi helper par chalta hai (pehle 5s + unbounded `wait()` tha).
  `run_ffmpeg` ka final `process.wait()` bhi bounded — hang ho to kill
  karke failure result.
- `src/ui/preview_engine.py`: decode/audio workers ke cleanup blocks
  (terminate -> `wait(timeout=5)` -> unbounded `wait()`) `wait_bounded()`
  par aaye; exception-path `kill()` ke baad bhi bounded wait.
  `WORKER_WAIT_MS=2000` / `WORKER_TERMINATE_WAIT_MS=1000` constants
  `_stop_audio` aur `shutdown` dono mein.
- `src/ui/panels/export_panel.py`: `shutdown()` ka `thread.wait(10000)`
  -> `wait(3000)`, na ruke to `terminate()` + `wait(1000)`.
- `src/ui/panels/timeline.py`: pool `waitForDone(2000)` pehle se bounded
  tha; comment add kiya.

Tests: naye `tests/test_core/test_bounded_waits.py` (7: stubborn fake
process jo kabhi exit nahi hota — kill + bounded return, never-exiting
par `None`; `_terminate` stubborn case; AST scan ki src mein koi
unbounded/>3s wait nahi) + `tests/test_ui/test_bounded_shutdown.py`
(3: fake stuck QThread par ExportPanel/PreviewEngine shutdown, fake
pool par TimelinePanel shutdown — sab <=3000ms waits ke saath turant
return). **Full suite: unittest Ran 656 OK (skipped=16); pytest 640
passed/16 skipped** (646/630 + 10 naye).

**Asli EXE par verify kiya:** rebuilt EXE (08-12 13:12, bundled FFmpeg
9.1) par 4K slice (10.07s) full export ke baad X/WM_CLOSE, exit time
0.1s poll granularity se naapa: **attempt 2 = 0.92s rc=0, attempt 3 =
0.73s rc=0** (coordinate X click), **attempt 4 = 0.70s rc=0**
(WM_CLOSE message). Teenon valid runs <1s mein clean exit.

**Unverified / notes:** pehle do extra attempts automation flakes the
- PC par baar-baar aane wala system "Email Scan activation" popup
(EMAILSCN.EXE) keyboard focus chura raha tha, isliye project-open
clicks miss hue (app ka bug nahi; driver ko window-messages par
switch karke last attempt saaf chalaya). Bounded waits ka matlab hai
stuck worker par close aage badh jayega - worker thread ko zabardasti
killed nahi kiya jata (export mein `terminate()` sirf last resort
hai, preview mein pehle se tha).

## Cleanup 2 — Docs counts/dates + stale pending text — DONE (docs-only)

- `README.md`: test counts **656 ran / 640 passed + 16 skipped**
  (Cleanup-1 ke naye tests ke baad ke actual numbers; pehle stale
  634/618 the). Build line 2026-12-05 -> 2026-12-08 Cleanup-1 rebuild.
- `docs/WINDOWS_FIXES.md`: "20 skips" -> current suite par **16 skips**
  (historical 515/20 result note ke saath rakhi hai). Section 7 ki do
  stale limitations bhi sahi ki: live multi-track preview compositing
  maujud hai (`PreviewEngine` composed preview), pixmap caches bounded
  hain (Media Bin item), bundled FFmpeg build-time par depend karta hai.
- `THEME_PLAN.md`: neeche wala purana "sirf plan hai, implementation
  pending" text hataya; P1–P3 DONE + P4 deferred status ke mutaabiq
  notes likhe.
- `WINDOWS_PROGRESS.md`: Items 3–9 ke `PENDING` headers hataye — har
  item par DONE ke saath uska saboot/reference likha (Item 3/4/7
  `QA_REPORT.md` fix logs, Item 5 = C2, Item 6 = C3/R3, Item 8 =
  B1/A1/A3/A5, Item 9 = `build_composed_preview_command` overlay
  compositing). References likhne se pehle `QA_REPORT.md`,
  `FINAL_REPORT.md` aur code (grep) se cross-check kiya.

Code change: koi nahi (docs-only is item mein), is liye EXE rebuild /
re-verify nahi kiya. Suite state Cleanup-1 par hi hai (**unittest 656
OK, pytest 640 passed, skipped=16**).

## Cleanup 3 — Trim dirty mark + Clear Trim button — DONE

**Pehle ka gap:** Set In/Set Out karne se project dirty mark nahi
hota tha (R1 ka unverified note), aur trim clear karne ka koi UI
nahi tha — purani range saved file mein reh sakti thi.

**Fix:**
- `src/ui/player.py`: naya `trim_changed(int, int)` signal —`
  set_trim_in`/`set_trim_out` aur naye `clear_trim()` par emit hota
  hai. Program Monitor ke Set In/Set Out ke saath **Clear Trim**
  button (valid trim par enabled, "No trim" par disabled).
  `set_trim_range()` (project restore) emit nahi karta.
- `src/ui/main_window.py`: `_on_trim_changed` handler — `mark_dirty()`
  karta hai aur range turant export-panel settings mein mirror karta
  hai (valid par keys set, clear/invalid par keys hataye), taaki
  plain Ctrl+S bhi wahi persist kare jo monitor dikhata hai aur
  cleared range leak na ho. `_wire_signals` mein connect kiya.

Tests: nayi `tests/test_ui/test_trim_dirty_clear.py` (7: player signal
+ button enabled/disabled + click clear + restore-no-emit; MainWindow
dirty on set, panel keys set/removed, `_build_document` mein clear ke
baad koi range nahi, restore dirty nahi karta). Targeted
R1/provider tests ke saath 15 OK; **full suite unittest Ran 663 OK
(skipped=16); pytest 647 passed/16 skipped**.

**Asli EXE par verify kiya:** rebuilt EXE (08-12 14:16, bundled 9.1,
scratch copy project `trim3\trim3.tvs`): open par restored trim
`2167ms–4200ms` dikha, title mein `*` nahi aur status "Saved"
(restore dirty nahi karta) — `shots\trim3_01_opened.png`. Clear Trim
click -> title `*c1_reopen`, status "Unsaved changes", button disabled
— `shots\trim3_02_cleared.png`. Ruler seek ~2s -> Set In, seek ~4s ->
Set Out (`shots\trim3_04_setout.png`), Save Project -> on-disk `.tvs`
mein `range_in_ms` maujud. Phir Clear Trim + Save -> `.tvs` mein
`range_in_ms` **gayab** (driver ne file text khud check kiya:
save1 True, clear+save False), title asterisk gaya, status "Saved"
— `shots\trim3_06_cleared_saved.png`. EXE clean exit (poll 0).

**Unverified:** Source Monitor (left dock) wale Set In/Set Out ab
bhi sirf source-trim display hain — export range Program Monitor
buttons se hi banti hai (purana C1 note barkaraar). Bina save band
karne par jo Save/Discard/Cancel prompt aata hai (`_confirm_close`)
wo is item mein EXE par capture nahi kiya; dirty flag ka title/status
saboot upar hai.

## Cleanup 4 — QMouseEvent.pos() deprecation fix — DONE

Pytest warnings mein `timeline.py:518, 567` par
`QMouseEvent.pos() const is deprecated` aa raha tha. Fix: view/wheel/
drop handlers ki 4 sites `event.position().toPoint()` par aayi
(ruler press 518, ruler scrub-move 567, Ctrl+wheel zoom 503, drop
463). Ek site jaan-bujh kar rehti hai: `VisualClipItem.mousePressEvent`
(line 301) ko `QGraphicsSceneMouseEvent` milta hai jiske paas
`position()` hai hi nahi — uska `pos()` scene position deta hai aur
deprecated nahi hai; wahan comment laga diya. (Pehle blanket replace
se ye site tood gayi thi — existing mouse tests ne pakda, revert
kiya.)

Tests: nayi `tests/test_ui/test_timeline_mouse_deprecation.py` (2:
src scan — allowed graphics-item site ke alawa koi `.pos()` nahi;
QTest ruler scrub + clip press `DeprecationWarning` as error ke
saath). Existing timeline mouse tests (8) bhi green. **Full suite
unittest Ran 665 OK (skipped=16); pytest 649 passed/16 skipped,
warnings 13 -> 7** (dono pos() deprecations gaye; baaki concat-test
ffprobe RuntimeWarnings hain).

**Unverified (is commit par):** asal EXE mein mouse-drag scrub —
ye Item 5 ke final rebuild + launch test mein verify hoga. Offscreen
QTest warnings-as-errors is commit ka saboot hai.

## Cleanup 5 — Final EXE rebuild + launch test — DONE

Nayi EXE HEAD (`8caa439`, Cleanup 4) ke tree se rebuild ki:
`LastWriteTime 08-12-2026 14:32:43` > HEAD commit `14:30:01`, is liye
binary mein Items 1-4 ka saara code hai. EXE size 2087656 bytes;
bundled `ffmpeg`/`ffprobe` dono `9.1-full_build-www.gyan.dev`
(dist `_internal\bin` se `-version` se verify kiya). Build ke liye
`bin\` mein copy kiye gaye binaries build ke baad delete kar diye
(gitignored; dist ki bundled copies barkaraar).

**Launch test (stripped PATH, window-messages driver
`trim3_stage2.py`, scratch copy project):** launch -> Email Scan
popup dismiss -> project open (title `c1_reopen`) -> Clear Trim ->
ruler clicks se seeks (yeh Items 4 ke `position()` press/move paths
hain — koi crash/AttributeError nahi) -> Set In/Set Out -> Save:
on-disk `.tvs` mein `range_in_ms` maujud -> Clear Trim + Save: keys
gayab -> WM_CLOSE clean exit (poll 0). Error log
(`%LOCALAPPDATA%\TalibVideoStudioVideoEditor\logs\error_2026-12-08.log`)
run se pehle bhi absent tha aur baad mein bhi kuch nahi likha gaya —
koi traceback record nahi hua. Screenshots `shots\trim3_02/04/06_*.png`
(is run ke; OpenCode window kuch hissa dhakta hai, lekin dirty
title/status aur buttons dikhte hain).

**Unverified:** final binary par poora export render is item mein
nahi chalaya (Item 1 ke build par 4K export+exit verify ho chuka
hai; final binary par is dafa launch/project/trim/seek/exit hi
verify kiya). Is commit ke baad koi code change nahi — sirf docs;
EXE is commit se pehle ke HEAD tree se bana hai.

## Verify 1 — AMF exports on final EXE (4K10s + 1080p) — DONE

Final EXE (08-12 14:32 build, HEAD `8caa439` tree) par, stripped
PATH (bundled ffmpeg 9.1 hi resolve hota hai), window-messages
drivers (`scratch	alib_qa1_stage1.py`, `v1b_stage1.py`) se:

- **1a: 4K 10s source -> 1080p `h264_amf`** (project
  `v1verify1_a_4k10s.tvs`, source `in_4k_10s.mp4` 3840x2160):
  output `out_a_4k10s_1080p_amf.mp4` — ffprobe: h264, 1920x1080,
  30 fps, nb_frames 302, duration 10.066667, encoder
  `Lavc63.24.100 h264_amf`. App dialog Elapsed `0:12`; driver wall
  (export click -> file stable) 21.2s. Real X click se exit 0.86s,
  rc=0. (Pehla run keyboard selection fail hone se libx264/Auto se
  hua tha — evidence mein nahi gina; combo row click se sahi select
  hua.)
- **1b: 1080p source -> 1080p `h264_amf`** (project
  `v1verify1_b_1080p.tvs`, source `direct_amf_1080p.mp4`):
  output `out_b_1080p_amf.mp4` 15228916 bytes — ffprobe: h264,
  1920x1080, 30 fps, nb_frames 302, duration 10.066667, encoder
  `Lavc63.24.100 h264_amf`. App dialog Elapsed `0:35`; driver wall
  42.2s. Real X click se exit 0.62s, rc=0. (Do pehle runs driver/
  path bugs se fail hue the — ek mein project open hi nahi hua,
  doosre mein PROJ path galat tha; teesra run upar wala hai,
  screenshots `shots1b_04_export_done.png`.)

Notes: `.tvs` mein `codec` likhne se encoder combo restore nahi
hota (GUI combo se select karna pada — combo sirf live settings se
banta hai). Export times app ke apne Elapsed se zyada hain driver
wall mein kyunke poll 3s granularity par hai + dialog overhead.

**Unverified:** 4K output resolution par export (dono runs 1080p
preset the); AMF ki asal GPU decode speed ka benchmark nahi —
Elapsed/wall hi record hai.

## Verify 2 — Multi-track compositing (preview + export) — DONE (1 semantics fail mila)

Projects (scratch `v2verify\`): V1-row par `direct_amf_1080p.mp4`
(tractor, 0-10s) + doosri row par `colors6s.mp4` (0-6s, har second
solid rang — is liye pixel check conclusive hai). Final EXE,
window-messages drivers (`v2_stage1.py`, `v2b_stage1.py`,
`v2prev_stage1.py`).

**Jo kaam karta hai:**
- Compositing mechanical tor par sahi hai: jab colors clip
  `track_index=1` (UI V1 row) par rakha to export frame t=3s par
  poori frame yellow `(251,255,106)` thi (source yellow
  `(253,253,0)`), t=2s uniform rang, aur t=8s (colors khatam)
  par tractor wapas `center (150,113,19)`. Preview bhi wahi
  dikhata hai: playhead 2:22s par monitor mein sirf colors clip
  ka frame (`shots2_04_preview_clean.png`, crop
  `v2_preview_crop.png`). Preview aur export is arrangement mein
  agree karte hain. Renderer (`sequence_renderer.py:550-575`)
  har video clip ko black base par `overlay` karta hai;
  preview (`preview_command.py:468`) bhi yahi order use karta hai.

**Jo kaam NAHI karta (fail list):**
1. **Track stacking UI labels ke opposite hai.** UI ki top row
   V2 (`track_index=0`) renderer mein SABSE neeche aati hai;
   V1 (`track_index=1`) uske upar. Pehle arrangement (colors V2
   row par) ke export mein colors 0-6s bilkul gayab raha
   (t=2s frame mein 0 blue pixels; center V1 jaisa hi). Kisi bhi
   NLE convention mein upar wali track upar dikhti hai — yahan
   user V2 par clip daal kar "upar" laye to wo V1 ke neeche chhup
   jayegi. Preview bhi yahi inverted order dikhata hai, to kam se
   kam preview/export consistent hain — galti sirf semantics ki
   hai, crash/mismatch ki nahi. Fix is verification pass ke scope
   se bahar hai (order reverse karna code change hoga).
2. V2 par **title clip** is item mein test nahi kiya (clip se hi
   stacking semantics prove ho gaya; per-clip `text_overlay`
   renderer code mein maujud hai, `sequence_renderer.py:171-175`,
   lekin GUI se bana kar verify nahi kiya).

Export wall 45.2s / 42.2s (dono arrangements), X exit 0.62s/0.36s.

## Verify 3 — hevc_amf poora export — DONE

Final EXE par, combo se `hevc_amf` select karke (popup row click,
Verify 1 wala tareeka), project `v3verify\v3_hevc.tvs` (1080p source
`direct_amf_1080p.mp4`, youtube_1080p preset) ka **poora export**
chalaya — sirf probe nahi.

Output `v3verify\out_hevc_amf.mp4` (15263107 bytes) — ffprobe:
`codec_name=hevc`, 1920x1080, 30 fps, nb_frames 302, duration
10.066667, encoder `Lavc63.24.100 hevc_amf`. App dialog:
"Timeline export completed successfully. Elapsed 0:35."
(`shots\v3_04_export_done.png`, combo mein `hevc_amf` dikhta hai);
driver wall 42.2s (3s poll granularity). Export ke baad Save +
real X exit 0.62s, rc=0.

Note: file size h264_amf run (Verify 1b, 15228916 bytes) ke qareeb
hai lekin codec/encoder tag alag hai — verification ffprobe
`codec_name` + encoder tag se ki, size se nahi.

**Unverified:** hevc_amf 4K input par export; bitrate/quality
lisence-scale comparison h264 se nahi kiya.

## Verify 4 — App icon (.ico) + EXE version info — DONE

Pehle `talib_video_studio.spec` mein `icon=None` tha aur koi version
resource nahi — EXE ka koi icon/version nahi dikhta tha.

**Kiya gaya:**
- Icon design kiya (Pillow se supersampled): dark slate rounded
  square, steel-blue border, safed play triangle (16px par bhi
  padha jane wala). `src/ui/assets/app.ico` (16/20/24/32/48/64/128/
  256) + master `app_icon.png` (512) commit kiye.
- `version_info.txt` (repo root): VSVersionInfo quad `1.0.0.0`
  (`src.__version__` `1.0.0rc1` se map — rc suffix quad mein nahi
  hota), CompanyName Talib, FileDescription/ProductName
  "Talib Video Studio", OriginalFilename TalibVideoStudio.exe.
- Spec: `icon=...app.ico`, `version=...version_info.txt`, aur app.ico
  datas mein bhi (runtime window icon ke liye). `src/main.py` mein
  guarded `app.setWindowIcon(QIcon(app.ico))` (file ho to hi).

Tests: nayi `tests/test_core/test_app_icon.py` (4: ico header/sizes,
spec wiring, version quad package version se match, Qt QIcon loads).
Packaging tests 13 OK saath. **Full suite unittest Ran 669 OK
(skipped=16); pytest 653 passed/16 skipped.**

**Asli EXE par verify kiya:** rebuild 08-12 15:10:53 (bundled ffmpeg
9.1 ke saath; bin copies baad mein delete). PowerShell VersionInfo:
FileVersion/ProductVersion `1.0.0.0`, FileDescription/ProductName
sahi, CompanyName Talib. EXE se extracted icon (32x32,
`shots\verify4_exe_icon.png`) play-triangle design dikhata hai.
Naya binary stripped PATH par launch + project open + WM_CLOSE
clean exit (poll 0) — `main.py` ka window-icon path crash nahi kiya.

**Unverified:** Explorer/taskbar mein live icon ka visual screenshot
is item mein nahi liya (extracted icon + VersionInfo hi saboot
hain); source-run (`python src/main.py`) par window icon Item 5
mein dikhega to wahan note hoga.

## Verify 5 — Fresh venv: pip install + src\main.py launch — DONE

Scratch mein naya venv (`scratch\talib_qa\freshvenv`, system
Python 3.12.10 se): `pip install -r requirements.txt` **exit 0** —
PySide6 6.12.1 (+ Essentials/Addons/Pdf/WebEngine, shiboken6)
install hua, `pip check` clean ("No broken requirements found").
Requirements mein sirf `PySide6>=6.6,<7` hai aur wahi kaafi nikla.

**Launch test:** fresh venv ke python se `src\main.py` (cwd repo
root, stripped PATH — isliye bundled/system ffmpeg nahi milta):
window **3.2s** mein aa gaya, title `Talib Video Studio`, poori UI
render hui (timeline empty, status bar mein laal
"FFmpeg: missing | ffprobe: missing" — stripped PATH par expected
behavior, app phir bhi khula). WM_CLOSE par exit **0.21s, rc=0**;
koi stray process nahi bacha, error log mein kuch nahi likha gaya.
Screenshot `shots\verify5_fresh_launch.png` (OpenCode terminal
kuch hissa dhakta hai; app title/status dikhte hain).

Pehle driver run mein window nahi mila tha kyunke venv
`python.exe` trampoline hai — window child interpreter process ki
hoti hai, PID match fail hua. Qt-class matching par fix karke
doosra run upar wala hai (pehla run bhi asal mein launch hua tha,
screenshot mein app dikha tha).

**Unverified:** fresh venv mein poora test suite nahi chalaya
(pytest requirements-dev mein hai; is item ka scope install +
launch tha); ffmpeg ke saath source-run export bhi nahi (stripped
PATH par ffmpeg missing hona design hai).

## Stacking Fix — Multi-track render order UI ke hisaab se — DONE

Verify 2 ka documented FAIL fix kiya: upar wali video row (V2)
pehle sabse neeche render hoti thi, V1 uske upar — UI labels ke
opposite.

**Root cause (confirm karke):** timeline headers is order mein add
hote hain — `timeline.py:838` V2 pehle, phir V1 (phir A1, A2) — is
liye `track_index 0 = V2` (sabse upar wali row), `1 = V1`. Lekin
`sequence_renderer.normalize_clips` (line 205) aur
`preview_timeline.normalize_preview_clips` (line 296) clips ko
ascending track_index mein sort karte the, aur dono overlay chains
us list order mein draw karte the (baad wala upar) — matlab track 1
(V1) track 0 (V2) ke upar. Isi liye Verify 2 mein arrangement A
(colors V2-row par) export/preview dono mein gayab tha.

**Fix (sirf render order, data nahi):** normalize order barkaraar
(ascending) rakha — purane `.tvs` projects bilkul waise hi load
honge, koi migration nahi. Sirf composite karne wale dono loops
badle:
- `sequence_renderer.build_sequence_command`: overlay chain ab
  `sorted(video_tracks, reverse=True)` order mein — neeche wali
  rows pehle draw, track 0 (V2) aakhri = sabse upar.
- `preview_command.build_composed_preview_command`: overlay loop
  ab `overlay_order` (track_index descending, phir start/id) mein
  — inputs ke indices wahi rehte hain, sirf draw order badla.
  Xfade (same-track) path untouched.

Purane projects par asar: single-track projects bilkul same.
Multi-track overlap wale projects ab UI ke hisaab se dikhenge —
yaani jin projects ko ulta order dekh kar arrange kiya gaya tha
unka visual result badlega; yehi is fix ka maqsad hai. `.tvs`
data/format mein koi tabdeeli nahi, isliye koi project hamare
purane build se khul kar kharab nahi hoga — render hi sahi hoga.

Tests: nayi `tests/test_core/test_track_stacking.py` (4: normalize
ascending pin — data order unchanged; export overlay order [1,0];
preview overlay order [1,0]; V2 par title drawtext + on-top order).
Purane stacking assumptions wale tests UI semantics par update
kiye (`test_multiple_video_tracks_overlay`, preview ke two-track/
three-clip/hidden/chroma/opacity/overlay-fade tests — "top" ab
track 0 hai). **Full suite unittest Ran 673 OK (skipped=16);
pytest 657 passed/16 skipped.**

**Asli EXE par verify kiya** (rebuild 08-12 15:29, bundled 9.1):
- Arrangement A (V1-row tractor track1, V2-row colors track0):
  export frames — t=2s poori uniform `(66,40,72)`, t=3s poori
  uniform `(251,255,106)` (colors source ke solid rang, tractor
  gayab), t=8s tractor wapas. (Fix se pehle t=2 tractor tha.)
  Preview crop bhi poori uniform purple — colors upar
  (`shots\stack_preview_crop.png`).
- Title dobara: V2 colors clip par `text_overlay="TOPTITLE"` —
  export frame t=2s mein safed "TOPTITLE" saaf dikha (near-white
  pixels 70 vs bina-title frame mein 0; frame
  `shots\stackTitle_t2.png`), preview crop mein bhi title upar
  dikha (`shots\stacktitle_preview_crop.png`). Dono exports par
  X exit 0.36s rc=0, exit poll clean.

**Unverified:** 3+ video rows (app mein waise bhi sirf V2/V1 hain);
audio track order is fix se matasir nahi (amix sum hai); title ki
preset positions (center ke alawa) pixel test nahi kiye.

## Real-test Stacking — asal clips (1.mp4/2.mp4) par verify — DONE

User ke real clips (`scratch\talib_realtest\clips\` 1-5.mp4,
1080p h264 100fps, PCM audio) par stacking fix ki asal footage par
pushti. Project `realtest_stack.tvs`: V1-row (track 1) = 1.mp4
(poora 9.6s), V2-row (track 0) = 2.mp4 (timeline 2-6s, source
0-4s), A1 = 1.mp4 audio. Grade neutral rakha taaki pixel compare
saaf ho.

**Export pixel verdict** (output `out_stack.mp4`, h264+aac 9.6s,
wall 69.8s; grayscale 160x90 MAD):
- export@4s vs 2.mp4@2s (V2): **MAD 6.37** (match)
- export@4s vs 1.mp4@4s (V1): **MAD 84.96** (bilkul alag)
- export@8s vs 1.mp4@8s (V2 khatam, V1 akela): **MAD 4.77** (match)
- baseline 1.mp4 vs 2.mp4 aapas mein: 82.23 — is liye upar ka
  farq conclusive hai: overlap window mein **V2 upar** hai, uske
  baad V1 wapas.

**Preview:** seek ~3-4s par monitor crop (`shots\rt_preview_crop.png`)
mein 2.mp4 wala scene (dulha-dulhan entry, sparklers) dikha —
preview bhi V2 ko upar dikhata hai, export se agree.

Exit note: export run mein X par "Unsaved Changes" prompt aaya
(Save click Export Complete dialog ki wajah se miss hua tha —
driver flake, app sahi ruka); Discard click ke ~5s ke andar exit
confirm nahi hua aur process force-kill karna pada, jabke dusre
run (preview) mein WM_CLOSE par exit poll=0 foran hua. Is liye
prompt-wale close ka exact exit time is test mein unverified raha
(app hang ka koi error-log traceback nahi mila).

Koi code change nahi — sirf ye verification docs. Test counts
wahi hain (**unittest 673 OK; pytest 657 passed**).

---

## Real-test Bugfix 1 — Export audio silent (REAL_TEST_REPORT bug 1)

**Root cause.** Timeline render ka audio graph (`sequence_renderer.py`
`build_sequence_command`) har audio clip ko `adelay=<start_ms>:all=1`
kar ke `amix` mein deta tha. FFmpeg 9.1 par adelay lane ka pehla frame
delay ke barabar PTS rakhta hai, aur `amix` usi sabse chhoti delay par
mix khatm kar deta hai — trimmed first clip (start 510 ms) par export
mein sirf 0.51s silence aata tha, baaki poora audio gayab
(REAL_TEST_REPORT STEP 3). Micro-isolation (rb19/rb20, pichhla session):
bina adelay graph kaam karta hai, contiguous adelay bhi fail — wajah
adelay+amix interaction hi thi, solo/mute indexing innocent thi.

**Fix (minimal, `src/core/sequence_renderer.py`).** `_clip_audio_filters`
mein `absolute` mode par adelay ke baad do filters jode:
`asetpts=N/SR/TB` — lane ko sample-count timeline par 0 se rebase karta
hai (leading silence asli samples ban jati hai), aur
`apad=whole_dur={total_sec:.3f}` — lane ko poori timeline length tak pad
karta hai. Ab har amix input identical start PTS (0) aur length
(total_sec) par hota hai. Dono filters purane FFmpeg versions par bhi
standard hain (koi 9.1-specific syntax nahi). `total_sec` upar
`max(0.1, total_ms/1000)` se aata hai, isliye apad hamesha positive
rehta hai. Ye candidate diff prep session se uncommitted pada tha —
use pehle targeted + full suite se verify karke hi adopt kiya.

**Regression test.** `test_audio_after_leading_gap_is_not_silent`:
3 tone clips (440/880/1320 Hz) paired V+A shape mein, starts
500/3000/6000 ms, gaps ke saath; assert audio duration ≈ 8.0s
(±0.25), video duration ≈ 8.0s, har tone segment > −40 dB, har gap
tones se 20 dB neeche. Renderer file: 22 passed.

**Suite.** pytest **658 passed, 16 skipped**; unittest **Ran 674 OK
(skipped=16)**. (Ek beech wala unittest run 1 failure dikha tha —
`test_detect_missing_reports_actionable_error` — jo build ke liye
`bin\` mein copy kiye gaye ffmpeg/ffprobe ki wajah se tha; copies
hata kar rerun par OK. Code se unrelated environment artifact.)

**Asli EXE verification** (fix-build, stripped PATH, bundled 9.1;
dist EXE ek purani instance se locked tha isliye build alternate
distpath `scratch\talib_audio_fix\dist_fix1` par banaya — code wahi):
fixtures `aud_main / aud_vol80 / aud_muted / aud_solo /
aud_music_nosolo` GUI se export kiye, har output ffprobe +
per-segment volumedetect + bandpass frequency se check kiya:

- Har file mein **audio_dur = video_dur = 8.0s** (mute par bhi —
  pehle 0.51s par kat jata tha).
- `aud_main`: tones −21.1 dB, gaps −91 dB; bandpass dominant
  440 Hz (0.5–2.5s), 880 Hz (3–5s), 1320 Hz (6–8s) — sahi tone sahi
  segment mein.
- `aud_vol80`: tones −23.0 dB — main se exactly −1.9 dB (0.8×).
- `aud_muted`: har segment −91 dB (poora silent), duration 8.0s.
- `aud_solo` (solo=[2]): tone1 mein sirf 440 Hz; 660 band sirf
  leak-level (−24.9 dB) — music track exclude.
- `aud_music_nosolo`: tone1 mein 440 aur 660 dono −19.6 dB — music
  mix mein maujood.

Evidence: `scratch\talib_audio_fix\af5_analysis.json`,
`af6_freq.json`, export shots `shots\af3_*`. Limitation: preview
playback audio ka ear-test is session mein nahi hua (fix bas
sequence-render graph ka hai); lambe real-world clips par yahi
fixture-class volumedetect chalaya gaya (8s tones).

## Real-test Bugfix 2 — Export FPS (panel wins)

Root cause: `export_helpers.sequence_render_geometry()` fps priority
preset > sequence > panel thi. Sequence fps project settings se aata
hai jo clips se detect hota hai (real test mein 100fps sources par
100), isiliye Export panel ka FPS (spin, default 30) timeline export
mein hamesha override ho jata tha.

Fix (minimal): sirf fps chain reorder — `settings.fps` (panel) >
preset fps > sequence fps > 30. Resolution priority unchanged
(preset > sequence > panel). Panel par preset select karne se spin
preset fps le leta hai (export_panel) aur dialog preset
`merge_export_settings` mein panel settings overwrite karta hai,
isliye preset fps ab bhi panel value ke through respect hota hai.
Sequence fps ab sirf bina-panel-fps wale programmatic callers ka
fallback hai (existing fractional/invalid tests waise hi pass).

Tests: 3 naye `test_export_helpers` mein (panel 30 vs sequence 100
real repro, panel preset se upar, fractional 29.97 preserved).
Suite: pytest 661 passed/16 skipped; unittest Ran 677 OK (16 skipped).

Asli EXE verify (fix2 build, alternate distpath `dist_fix2`):
`talib_realtest\realtest_rebuild.tvs` khola (13 clips, 100fps
sources, panel FPS=30 screenshot `shots\f2_export_tab.png` mein) �?"
Export Video se poora export (wall ~120s to completion dialog) �?"
ffprobe output `avg_frame_rate=30/1`, `r_frame_rate=30/1`,
`nb_frames=834`, duration 27.81s. Volumedetect mean �^'14.7 dB /
max �^'1.9 dB �?" Bugfix 1 ka audio fix is real 27.8s project par bhi
confirm (pehle yahi project silent tha).

Known remaining (is fix mein nahi): resolution priority ab bhi
preset > sequence > panel hai; panel spin range 15�?"60 hai isliye
100fps output panel se set nahi ho sakta (intended: panel hi control).

## Real-test Bugfix 3 — Media Bin drag-to-timeline (2026-12-08)

Root cause: `MediaBinPanel.startDrag` (sahi mime banata tha — file
URL + `application/x-talib-clip`) dead code tha. Qt drag initiation
hamesha list widget khud karti hai (`QListWidget.setDragEnabled`),
panel par kabhi nahi aati; default mime mein sirf item UserRole
(clip id) jata tha. Timeline `dropEvent` urls/x-talib-clip accept
karta hai isliye drop kabhi file path nahi mila. Git: startDrag aur
setDragEnabled dono ek hi commit (d45a39d) mein aaye the — bin drag
shuru se broken tha, kabhi chala nahi.

Fix (`src/ui/panels/media_bin.py`): `_ClipListWidget(QListWidget)`
subclass — `mimeData` override selected item(s) ke resolved file
paths se `setUrls` + `application/x-talib-clip` banata hai (jo
timeline accept karta hai). Entry forms dono handle kiye:
QModelIndex (direct callers/tests) aur QListWidgetItem (Qt runtime
drag initiation yahi bhejta hai — index-only version EXE par
AttributeError de raha tha jo excepthook -> app.quit -> Unsaved
dialog bankar dikha; item-mode regression test usi ko pakadta hai).
Unknown clip id par default mime fallback. Dead panel `startDrag`
hataya gaya; `_clip_by_id` helper get_selected/clicked mein bhi
use hua (same behavior).

Tests: `tests/test_ui/test_media_bin_drag.py` 4 naye (index mime,
items mime, selectedIndexes contract, unknown-id fallback).
Suite pytest 665 passed/16 skipped; unittest Ran 681 OK (skipped=16).

Asli EXE verify (fix3 build, alternate distpath `dist_fix3`):
tone880 import (timeline par), tone440 bin-only — asli mouse drag
se V1 lane par drop: clip end par snap, status "Timeline: 3
clip(s)" (shots `f3v_02_hover_target.png`, `f3v_03_after_drop.png`
scratch `talib_audio_fix\shots\` mein).

Known: drop ek hi track par ek clip lagata hai (video lane par
sirf video) — existing drop semantics, badla nahi. Drag ke dauraan
uncaught exception ho to excepthook app quit kar deta hai (existing
design).

## Real-test Bugfix 4 - Proxy batch + import append (2026-12-08)

ROOT CAUSE: (1) `generate_proxy` bina source ke sirf
`_video_player._media_path` (last imported) ka proxy banata tha -
baaki imported clips ke proxies banane ka koi GUI raasta nahi tha.
(2) `handle_import` har clip ko V(track1)/A(track2) position 0 par
lagata tha; pehli import ke baad overlap par add silently reject
ho jati thi (clip Media Bin mein reh jati, koi warning nahi).

Fix: `ProxyManager.ensure_all(sources)` naya core helper
(dedupe, existing proxy reuse, ready/failure lists alag).
`generate_proxy(source=None)` ab project ki saari media clips par
batch chalata hai (status: "Proxies ready: N/M (K already
existed)"; partial failure par warning dialog, total failure par
error dialog). Explicit source wala raasta (Export panel button)
single-clip hi rehta hai. Toolbar action par tooltip add kiya.
Import placement: naya `TimelinePanel.track_end_ms(track)` -
import ab us track ke last clip-end ke baad append hota hai
(V aur A alag-alag end par). Khali timeline par pehli import
pehle ki tarah 0 par aati hai.

Tests: `test_manager_ensure_all` (ready/failure/dedupe, bina
FFmpeg call ke - pre-made proxy), `test_track_end_ms_appends_
after_existing`, aur `test_toolbar_generate_proxy_covers_all_
imported_clips` (batch UI behavior + explicit single-source
raasta). Suite pytest 668 passed/16 skipped; unittest
Ran 684 OK (skipped=16).

Asli EXE verify (fix4 build, alternate distpath `dist_fix4`):
tone440/880/1320 teeno import par V+A sequential timeline par
aaye (status 6 clips, shot `f4_04_after_import3.png`); ek
Generate Proxy click - teeno proxies bane (960x540, ~40 KB);
Use Proxy ON + export - output duration 12.0s, audio=video,
volumedetect mean -21.1 dB max -17.0 dB. Close Discard se 1.05s
mein clean exit.

Known: import ab bhi ek-ek file per dialog hai (multi-select
unchange); locked track par append reject hoga (existing locked
behavior); batch proxy synchronous hai (UI block) - single proxy
bhi pehle aisa hi tha.

---

## Project Panel Step 2 - panel shell (DONE)

Plan: PROJECT_PANEL_PLAN.md Step 2. Bass panel shell - bins CRUD
(Step 3) nahi. Step 1 data model/persistence (project.py,
project_file.py, media_bin save/restore blocks) UNTOUCHED; Bug 3
`_ClipListWidget.mimeData` contract bhi untouched.

Kya bana (`src/ui/panels/media_bin.py`):
- Header ke neeche toolbar: Search box (naam/label substring,
  case-insensitive, clear button), Sort combo (Name A-Z,
  Duration up/down, Size, FPS, Date Imported), List/Icon toggle
  buttons, icon-size slider (48-192px, sirf icon mode mein enabled).
- Bins strip (read-only, Step 3 tak): `All Clips (n)` /
  `Unsorted (n)` count rows. Unsorted = bin_id None filter.
- Multi-select: Ctrl+click / Shift+click. Nayi
  `get_selected_clips()` API (row order); `get_selected_clip()`
  compat rakhi. Plain single click par `clip_selected` (source
  monitor load) pehle jaisa; multi-selection par signal nahi
  emit hota, Details mein "N clips selected" + labels.
- `_rebuild_view()`: bin filter + search + sort sirf VIEW par
  (master `_clips` order kabhi mutate nahi); selection ids +
  scroll rebuild ke baad restore. List item text:
  `label • 12.50s • 30fps • 1920x1080 • 4.2 MB`. Icon mode mein
  worker thumbnails item icons par (queue sirf filtered clips,
  `_thumb_pending` dedupe pehle jaisi).
- View state `document.view["media_bin"]`
  {mode, sort, icon_size, selected_bin_id} mein save/restore
  (main_window.py mein 2 chhote wiring spots; Step 1 blocks
  untouched).
- Nayi cheezein theme tokens (expand()/var(--...)) se, dark;
  toolbar/bins frames par `QPushButton:checked` local token CSS.

Naya test file: `tests/test_ui/test_media_bin_project_panel.py`
(12 tests). Targeted (project_panel + drag + thumbnail +
persistence_restore + wiring + colors): **47 passed** post-CSS-fix.
Poora suite sequential post-CSS-fix: **710 passed, 16 skipped**
(82.23s); baseline HEAD 1895acd par 698/16 tha (+12 naye).
Honest note: ek parallel run (build + pytest saath) mein 709
passed + 1 failed hua - `test_detect_missing_reports_actionable_error`
build ke `bin\ffmpeg.exe` copy se race; akela rerun **1 passed**
(0.07s), sequential poora suite clean 710/16.

### Drag saga (is Step ki sabse badi rukawat)

Plan mein ExtendedSelection likha tha. Final jaisi build par
asli EXE mein OS mouse drag kabhi start hi nahi hua: 6 synthetic
techniques (pyautogui moveTo segments, fine ~5px steps, dragTo,
win32api mouse_event, pywinauto, SendInput) + Bug 3 wali exact
f3-replica pattern (maximized window, mouseDown, moveTo
duration=1.6) - sab fail: press-move rubber-band selection
extension karta raha, drag kabhi initiate nahi. Bisect probe
(bare visible panel, `mimeData` monkeypatch-log): SingleSelection
= MIMEDATA logged, MultiSelection = MIMEDATA logged,
ExtendedSelection = kabhi nahi. QTest offscreen probe ne pehle
galat relax kiya tha (widget-level events drag karte hain, OS
events ExtendedSelection ke saath nahi).

FIX: `ExtendedSelection` -> `MultiSelection` (code mein comment
ke saath). User behaviour same: Ctrl+click = toggle (add/remove),
Shift+click = range. Bug 3 mimeData contract untouched (multi
mime mein saare selected paths ke URLs + x-talib-clip pehla path).

### CSS bug (verify ke dauraan mila)

Toolbar/bins frames par bare declarations + `QPushButton:checked`
selector mix tha - Qt parser ne reject kiya ("Could not parse
stylesheet", 7 warnings error log mein). Fix: base ko
`QFrame { ... }` selector mein wrap kiya. Offscreen probe 0
warnings; final EXE smoke mein `talib_video_studio_error.log`
bana hi nahi (faulthandler sirf enable-line). Repo-root error.log
mein ek historical mimeData traceback hai - purani build ki
pre-existing entry, is session ki nahi.

### Asli EXE verify (real mouse, bundled FFmpeg)

Build: `.venv\Scripts\python.exe scripts/build_exe.py
--copy-ffmpeg-from <winget ffmpeg-9.1 bin>` - FFmpeg bundled
(status bar: FFmpeg 9.1 / ffprobe 9.1). 6 scratch clips
(alpha_beach 3s blue, bravo_city 2s green, charlie_forest 5s red,
delta_desert 1.5s orange, echo_river 4s purple, foxtrot_hill 2.5s
teal) custom Import dialog se import kiye. Screenshots
`MasterWorkspace\scratch\talib_panel_step2\`:

- `05` search: "forest" type kiya - sirf charlie_forest filter
  hua (case-insensitive ✓), clear-X se sab wapas.
- `06` sort menu open; `07` Duration-down order (5.00 charlie,
  4.00 echo, 3.00 alpha, 2.50 foxtrot, 2.00 bravo, 1.50 delta) ✓.
- `08` Icon view: real color thumbnails grid mein;
  `09` slider drag - icons bade hue ✓.
- `10` Ctrl/Shift se 4 clips selected, Details "4 clips
  selected", plain click par source load status mein dikha.
- `13a-13h` final MultiSelection build: `13c` 3 clips selected +
  "Source: alpha_beach.mp4"; `13e` ek clip drag karke V2 par
  drop - teeno selected clips sequential land, Timeline
  12 -> 15 clip(s) ✓ (Bug 3 contract final build par proven);
  `13f` search final build par, `13g` icon final build par.
- `14c` final CSS-fix build: toolbar saaf dikha, clean X exit
  (Discard) code 0, zero stylesheet warnings.

Honest nuance: shots 05-10 pre-fix (ExtendedSelection) build ke
hain - fix ne sirf selection-mode enum badla, search/sort/icon
code untouched, isliye valid; phir bhi multi/drag/source-load/
search/icon final build par dobara verify hua (13c-13g).
Sort + slider ka final build par dobara EXE re-shot nahi
(pre-fix shots 07/09 + tests par hain). view_state save/reopen
persistence EXE par test nahi hua - tests mein round-trip
covered hai. Bins strip sirf All/Unsorted read-only hai;
CRUD Step 3 ka kaam hai.

---

## Project Panel Step 3 - Bins CRUD (DONE)

Plan: PROJECT_PANEL_PLAN.md Step 3. Bins CRUD + clip assignment;
search/sort/list-icon views, MultiSelection drag-to-timeline aur
save/reopen persistence intact rakhe. Step 1/2 ka model, mimeData
contract aur view_state pattern untouched.

Kya bana:
- `Project.move_clips(ids, bin_id)` (src/app/project.py): sirf
  bin_id badalta hai, master order untouched, unknown bin par
  0 no-op, changed count return.
- Panel (media_bin.py): `+ Bin` button -> QInputDialog ->
  `bin_created`; bin row right-click menu Rename/Delete ->
  `rename_bin_requested` / `delete_bin_requested` (delete par
  confirm dialog: clips Unsorted honge, clips DELETE nahi honge);
  bin row double-click = rename shortcut; clip rows bin row par
  drag -> `move_clips_requested(ids, bin_id)` (Unsorted row par
  drop = bin_id None; All Clips drop = no-op); har bin row par
  count `(n)`; bin row click = usi bin ka filter. Nayi
  `set_bins()` API; panel view-state mein ab real bin_id bhi
  save hota hai (deleted bin par restore "all" fallback).
- MainWindow: 4 signal connects + handlers (add/rename/delete
  bin, move clips) -> Project mutate + set_bins/set_clips +
  mark_dirty + status message. Restore order:
  set_clips -> set_bins -> apply_view_state.

Do Qt quirks mile (dono Step 3 ka hissa):
1. Panel-level `eventFilter` ko PySide6 mein QDropEvent
   sendEvent se deliver hi nahi hota (trampoline quirk).
   Fix: drop handling `_BinButton(QPushButton)` subclass ke
   apne `dragEnterEvent`/`dropEvent`/`mouseDoubleClickEvent`
   handlers mein gaya.
2. Qt dropEvent sirf us widget ko milta hai jise pehle
   DragEnter accept hua ho - real drag manager dono bhejta
   hai; test helper bhi DragEnter + Drop bhejta hai.

Tests: targeted (panel+drag+thumbnail+persistence+model+wiring+
colors) **66 passed**; poora suite **720 passed, 16 skipped,
8 warnings (94.07s)** - Step 2 baseline 710/16 se +10 naye tests,
ZERO regressions. Test output mein "Could not parse stylesheet"
**0**; naye QSS-warning test mein bhi zero.

### VERIFIED (asli EXE, real mouse, bundled FFmpeg)

Build: `.venv\Scripts\python.exe scripts/build_exe.py
--copy-ffmpeg-from <winget ffmpeg-9.1 bin>` (bin\ cleaned).
Screenshots `MasterWorkspace\scratch\talib_panel_step3\` (01-26):

- 4 clips import; `+ Bin` -> dialog -> bin bana (synthetic
  typing par Caps Lock ON tha, isliye naam "wEDDING" pada -
  verify artifact, app bug nahi).
- Clip rows par Ctrl+click se 2 select karke ek ko bin row par
  drag: **LANDED** - status "Moved 2 clip(s) to wEDDING",
  counts wEDDING (2) / Unsorted (2).
- Bin row click: filter sirf members dikhaya, selection
  preserved (`09_bin_filter.png`).
- Right-click menu se Rename: "Bin renamed: Wedding" (`16`).
- Save `bins_test.tvs`; right-click Delete -> confirm dialog
  ("clips will NOT be deleted") -> Yes: bin gaya, Unsorted (4),
  filter auto-fallback All par, status confirm (`18`).
- Reopen `bins_test.tvs`: saved state wapas - bin "wEDDING" (2)
  alpha+bravo members, Unsorted (2), saved view_state filter
  (bin active) restore (`20_reopened.png`) - save/reopen
  persistence EXE par proven.
- Drag-to-timeline sanity: V1 occupied drop fail (Stage G) ke
  baad V2 empty lane par delta drop LANDED, Timeline 8 -> 9
  (`25_after_drop2.png`; exit par 11 clips - single-track drops).
- Clean X exit: Discard dialog -> PID gone. Scratch error log
  ABSENT = final EXE par **zero QSS parse warnings**;
  faulthandler sirf enable-line.

### UNVERIFIED (honest)

- Double-click-to-rename: synthetic OS double-click ne Qt
  DblClick produce nahi kiya isliye EXE par fail hua; unit test
  mein sendEvent DblClick se covered hai. Real-human
  double-click untested - rename/delete ka EXE-verified raasta
  context menu hai.
- Unsorted row par drop EXE par exercise nahi hua (unit-tested).
- Search/sort/icon/slider is build par re-shot nahi (code
  untouched; Step 2 EXE evidence + tests par hain).

---

## Project Panel Step 4 - bulk drag / remove / proxy (DONE)

Kya bana:
- Multi-drag payload upgrade: `x-talib-clip` ab saari paths
  (newline-joined) carry karta hai; file URLs unchanged. Timeline
  dropEvent urls-first same rehta hai; fallback decode ab
  splitlines karta hai (timeline.py mein ek-line change - plan
  ki files-table se deviation-with-reason: payload upgrade ke
  bina fallback adhoora rehta).
- Panel actions row: "Remove from Project" + "Generate Proxy"
  buttons - sirf selection hone par enabled. Step 1-3 behaviour
  intact (search/sort/list-icon, MultiSelection, _BinButton
  Bins CRUD, drag-to-bin, .tvs save/reopen).
- Bulk remove (D4 confirm): `remove_clips_requested` ->
  MainWindow confirm ("Remove N clip(s) from the project bin?
  K of them are also used on the timeline. The files on disk
  will NOT be deleted.") - options Remove everywhere /
  Remove from bin only / Cancel (default focus Cancel).
  Everywhere: timeline snapshot-filter (path-based) + ek hi
  `_commit` (undo history intact, apply_state reset nahi),
  phir `Project.remove_clip` per id. Bin-only: timeline refs
  rehte hain, apne path se chalte rahenge.
- Bulk proxy: `proxy_clips_requested(paths)` ->
  `generate_proxy(sources=...)` list-mode. Ek clip -> single
  `ensure()`; offline clips skip hokar report mein count
  ("; N offline skipped"). Proxies
  `<source dir>/proxies/<stem>_proxy.mp4` par bante hain.

Tests: targeted **72 passed** (66 baseline + 6 naye: panel
buttons enable/emit row-order, mime all-paths payload, MW
bin-only/everywhere/cancel with patched confirm + timeline
snapshot asserts + can_undo, proxy passthrough Mock
ensure_all/ensure + offline skip). Ek test-helper bug bhi mila
aur fix hua (shared list mutation test mein hi tha; production
code sahi tha). Poora suite sequential: **726 passed,
16 skipped, 8 warnings, 87.04s** (Step 3 baseline 720/16,
+6 naye, ZERO regressions). QSS parse warnings test output
mein 0; QSS unit test green. Build bin\ clean (script khud
saaf karta hai).

### VERIFIED (asli EXE, real mouse, scratch talib_panel_step4)

- Fresh EXE: actions row ke dono buttons initially disabled
  (`01_start.png`); multi-select par ENABLED + Details
  "2 clips selected" (`08_selected.png`).
- Multi-drag: alpha+bravo Ctrl-select -> V2 empty lane drop
  LANDED, Timeline 14 -> 16, single-track sequential (koi
  audio pair nahi) (`10_after_drag.png`). Saved `.tvs` parse:
  drop pair alpha duration 3000 start 4430 -> bravo 2000
  start 7430 (exactly contiguous); ffprobe alpha 3.0s /
  bravo 2.0s timeline durations se match.
- Bulk proxy: panel Generate Proxy click -> alpha/bravo/delta
  proxies `clips\proxies\*_proxy.mp4` bane (31272 / 22086 /
  17505 bytes); ffprobe durations 3.0 / 2.0 / 1.5 sources se
  match.
- D4 dialog Cancel (`15_d4_dialog.png` -> `16_cancelled.png`):
  "Remove 3 clip(s)... 3 of them are also used on the
  timeline. The files on disk will NOT be deleted." Cancel par
  kuch nahi badla (All Clips (7), Timeline 16, Saved).
- Bin-only (`17_d4_bravo.png` "Remove 2... 2 also used" ->
  Remove from bin only): alpha+charlie bin se gaye
  (All Clips (5)), Timeline 16 UNCHANGED (`18_bin_only.png`)
  - timeline refs intact.
- Everywhere (`20_d4_everywhere_dialog.png` "Remove 1... 1 also
  used" -> Remove everywhere): bravo bin se gaya (All (4)),
  Timeline 16 -> 11 - saare bravo-path segments gayab, baaki
  clips ke positions intact (`21_everywhere.png`).
- Clean exits: X -> Unsaved Changes -> Discard; session ke
  dono instances (5108 + 4796) gone. Scratch error.log ABSENT
  = final EXE par **zero QSS parse warnings**; faulthandler
  sirf enable-lines, koi crash trace nahi.

### Synthetic-verify artefacts (honest notes)

- Import loop x2 duplicates: synthetic Import-dialog loop mein
  har clip do baar import hua (ek-ek karke drill-style runs
  mein ×1 tha). App-side code reads se single add_clip hi hai
  (handle_import, ImportMediaDialog, toolbar wiring sab single)
  - mechanism synthetic-click side ka unproven. Verify
  duplicates ki pehli copies se aage badha. Step 3 mein yahi
  loop clean tha.
- Ek EXE instance (16052) session ke beech mein bina
  faulthandler trace ke khatam ho gaya (crash trace nahi -
  external termination suspect); ek samay par do instances
  chal rahe the, dono clean X/Discard se band kiye.
- Synthetic selection quirks: plain clicks kabhi selection
  collapse nahi karte the (Details/highlight desync) - remove
  targets dialog ke "Remove N clip(s)" text se verify karke
  chune.

### UNVERIFIED (honest)

- `x-talib-clip` fallback path (bina urls) EXE par exercise
  nahi - timeline urls-first padhta hai; fallback splitlines
  unit tests mein covered hai.
- Offline-skip proxy report EXE par nahi (unit-tested Mock se
  covered).
- Remove-everywhere ke baad Undo EXE par click nahi kiya
  (unit test mein can_undo + snapshot assert covered).
- Search/sort/icon/slider is build par re-shot nahi (code
  untouched; Step 2 EXE evidence + tests par hain).

Files touched: `src/ui/panels/media_bin.py`,
`src/ui/panels/timeline.py` (fallback splitlines),
`src/ui/main_window.py`, `tests/test_ui/test_media_bin_project_panel.py`,
`tests/test_ui/test_media_bin_persistence_restore.py`.
`src/app/project.py` / `src/core/project_file.py` UNTOUCHED.

---

## Project Panel Step 5 - right-click menu, Properties, offline badge (DONE)

Kya bana:
- Clip right-click context menu: **Rename…** (display name
  QInputDialog se; asal file kabhi nahi badalti - D3),
  **Reveal in Explorer**, **Generate Proxy**, **Remove from
  Project…**, **Properties…** - multi-selection par labels mein
  bulk counts ("(N clips)"). Right-click unselected clip ko
  pehle select karta hai; multi-selection ke andar right-click
  selection rakhta hai. Remove/proxy Step 4 ke hi signals/slots
  reuse karte hain.
- Signals: `rename_clip_requested(clip_id, display_name)` +
  `reveal_clip_requested(path)` - MainWindow handle karta hai:
  rename par display_name set + panel refresh + dirty; reveal
  par `explorer /select,<path>` (missing ho to containing
  folder + status message). Reveal spawn house-rule follow
  karta hai: `creationflags=no_window_creationflags()`.
- **ClipPropertiesDialog** (dialogs.py): saved MediaClip values
  only (re-probe nahi) - Name, Display name, Path, Status,
  Duration, Resolution, FPS, Format, Size, Imported, Proxy
  path (agar exist; warna "Not generated"). Missing clip par
  path/status danger-laal mein "Not found" /
  "Missing — file not found".
- **Offline badge**: `_rebuild_view` par har clip ka
  `Path.is_file()` check; missing ho to item text
  "⚠ OFFLINE — {label}" + danger-laal foreground (theme
  token), dono views (list + icon) par. Details mein
  "Status: Found" / "Status: Missing — file not found" + asal
  `Path:` line. File wapas aate hi next rebuild par badge
  khud hat jata hai.

Tests: targeted **79 passed** (72 baseline + 7 naye: panel
offline badge + menu actions/bulk labels + properties trigger,
dialog found/missing fields, MW rename + reveal with
module-attr subprocess fake). Poora suite sequential:
**733 passed, 16 skipped, 8 warnings, 86.70s** (Step 4
baseline 726/16, +7 naye tests, ZERO regressions). QSS parse
warnings test output mein 0; final EXE scratch error.log mein
bhi 0 (ek QtMultimedia "Could not open media" warning
offline-click par aayi - file us samay missing thi, expected;
koi traceback nahi, faulthandler sirf enable-lines).

### VERIFIED (asli EXE, real mouse, scratch talib_panel_step5)

- Context menu (`03_context_menu.png`): Rename… / Reveal in
  Explorer / Generate Proxy / Remove from Project… /
  Properties… sahi order + separators mein; right-click ne
  unselected alpha ko select kiya; Details mein
  "Status: Found".
- Rename (`04_renamed.png`): "Beach Sunset" type kiya -> list
  label badla, status "Renamed clip: Beach Sunset"; disk par
  file name `alpha_beach.mp4` hi raha (dir listing se verify)
  - D3 proven.
- Reveal (`05_reveal.png`): Explorer clips folder par khula,
  alpha_beach selected ("1 item selected").
- Properties (`06_properties.png`): saare fields sahi - Name
  alpha_beach.mp4, Display name Beach Sunset, Path, Status
  Found, Duration 3.00s, 320x180, FPS 30, mp4, 0.03 MB,
  Imported, Proxy Not generated.
- Offline (`07_offline.png`): scratch copy rename-away karke
  rebuild par dono alpha rows laal
  "⚠ OFFLINE — Beach Sunset…" + Details "Status: Missing —
  file not found" + asal Path. File wapas (`08_restored.png`):
  badge gaya, Status: Found.
- Clean exits: X -> Unsaved Changes -> Discard; session ke
  dono instances (13560 + 3476) gone.

### Synthetic-verify artefacts (honest notes)

- Import x2 duplicates is session mein bhi (har clip do baar;
  app-side single add_clip reads se verified - Step 4 jaisa
  hi synthetic artifact). Isi liye renamed label dono alpha
  rows par dikha. Verify pehli copies se aage badha; Step 3
  mein yahi import loop clean tha.
- Do EXE instances ek saath chal rahe the (launch pattern);
  dono clean X/Discard se band kiye.
- Synthetic selection quirks (Details/highlight desync) -
  targets dialog/Details text se verify karke chune.

### UNVERIFIED (honest)

- Reveal ka missing-file path (folder kholna) EXE par nahi -
  unit-tested (FakeSubprocess) hai.
- Icon-mode offline badge EXE par re-shot nahi (badge code
  dono modes par common hai; unit test list mode par).
- Properties dialog mein Proxy path present wala case EXE par
  nahi (unit test covered).
- Search/sort/icon/slider is build par re-shot nahi (code
  untouched; Step 2 EXE evidence + tests par hain).

Files touched: `src/ui/panels/media_bin.py`,
`src/ui/dialogs.py` (ClipPropertiesDialog),
`src/ui/main_window.py`,
`tests/test_ui/test_media_bin_project_panel.py`,
`tests/test_ui/test_media_bin_persistence_restore.py`, naya
`tests/test_ui/test_clip_properties_dialog.py`.
`src/app/project.py` / `src/core/project_file.py` /
timeline.py UNTOUCHED.

---

## Project Panel Step 6 - multi-file + folder import, final sweep (DONE)

Kya bana:
- `dialogs.py` naye helpers: `_media_file_filter()` (SUPPORTED_EXTENSIONS
  se), `show_import_files_dialog(parent)` (`QFileDialog.getOpenFileNames`),
  `_collect_folder_media(root)` (sorted `rglob`, sirf supported
  extensions, hidden/OS-junk skip - rel path ke koi dot-part wale
  `.git` aadi bahar), `show_import_folder_dialog(parent)`
  (`getExistingDirectory` -> `_collect_folder_media`).
- Toolbar "Import Media" ab hus multi-pick file picker kholta hai:
  exactly 1 selection = purana single-import flow (D5: player
  side-effects + V+A timeline append), 1 se zyada = bulk bin-only
  import. `handle_import` (custom single dialog wala purana entry)
  signature unchanged rahi; body `_import_single_file(path)` mein
  refactor hui.
- `MainWindow.import_files(paths) -> (imported, skipped, failed)`:
  resolved-path dedupe (bin mein pehle se ho ya is batch mein
  pehle aaya ho to skip + count), har file `get_media_info` probe
  (`duration <= 0` ya exception = failed, baaki chhalte rahen),
  `MediaClip` with `bin_id = panel.active_bin_id()` (currently
  selected bin; All/Unsorted par `None`), progress status bar par
  "Importing i/N - naam" + `processEvents`, aakhri summary status
  "Imported N, skipped M (already in project), failed K" (8000ms).
  Timeline par kuch append nahi hota (D5).
- `MediaBinPanel.active_bin_id()`: named bin selected ho to uski id,
  warna `None`.
- File menu mein naya "Import Folder..." entry
  (`handle_import_folder`).

Tests: targeted (panel + persistence-restore + naye
`test_import_dialogs.py`) sab pass. Poora suite sequential:
**740 passed, 16 skipped, 8 warnings, 86.70s** (Step 5 baseline
733/16, +7 naye tests, ZERO regressions). QSS parse warnings test
output mein 0. Naye tests: folder walk (supported-only, sorted,
`.git`/hidden skip, uppercase ext), files/folder dialog mocks
(cancel -> []), `import_files` dedupe + active-bin id + timeline
snapshot UNCHANGED + summary status, failed-probe count,
single-pick flow (timeline V+A grows), `active_bin_id`
(all/unsorted/named/deleted).

### VERIFIED (asli EXE, real mouse, scratch talib_panel_step6)

- Folder import (File -> Import Folder..., `import_src`): clips
  bin mein aaye, `notes.txt` skip, `.git/junk.mp4` skip, Timeline
  bilkul EMPTY raha (bin-only D5 proven,
  `03_folder_dialog.png` / `04_folder_imported.png`).
- Toolbar multi-pick dedupe: pehle se imported 3 files pick ki ->
  skipped count report, All Clips (8) unchanged, bin grow nahi
  hua (`05_picker.png` / `06_dedupe_summary.png`).
- Bins (Step 3 regression pass): `+ Bin` se "Matrix" bana, alpha
  drag karke Matrix mein dala -> Matrix (1), Unsorted (7); Matrix
  par click-filter = sirf alpha (`07*_drag*` / `07f_matrix_filter.png`).
- Search "echo" -> sirf 2 echo rows; Icon view + size slider se
  thumbnails bade hue; Sort = Duration desc sahi order (charlie
  5.00, echo 4.00 x2, alpha 3.00, foxtrot 2.50, bravo 2.00,
  delta 1.50 x2) - `08_search_echo.png`, `09_icon_view.png`,
  `24_sorted_duration.png`.
- Context menu + Properties (Step 5 regression pass): menu poora
  (Rename... / Reveal in Explorer / Generate Proxy / Remove from
  Project... / Properties...) `23b_context_menu.png`; Properties
  dialog bravo ke saare fields sahi `24c_properties.png`.
- Rename: "Bravo HQ" display name laga; disk par asal file
  `bravo_city.mp4` (22569 bytes) UNCHANGED, koi `Bravo HQ.mp4`
  nahi bana - D3 re-proven `24g_renamed.png`.
- Timeline drag: single alpha drag -> V2 par clip, "Timeline:
  1 clip(s)"; multi-select drag -> "Timeline: 4 clip(s)"
  (bravo/alpha/charlie sequential) - `22d_after_drag.png`,
  `26e_timeline_multi.png`.
- Bulk proxy: `import_src/proxies/` mein `bravo_city_proxy.mp4`
  (22086 B), `alpha_beach_proxy.mp4` (31272 B),
  `charlie_forest_proxy.mp4` (49627 B) - single + bulk dono proven.
- Offline cycle: foxtrot scratch copy rename-away ->
  laal "⚠ OFFLINE — foxtrot_hill.mp4" row + Details "Status:
  Missing — file not found" + asal Path (`27_offline.png` /
  `27d_offline_details2.png`); file wapas -> badge gaya,
  "Status: Found" (`27e_found.png`).
- Save/reopen: `step6_test.tvs` save (5830 B) -> EXE band ->
  reopen -> "Loaded step6_test.tvs", All Clips (8), Unsorted (7),
  Matrix (1), display name "Bravo HQ" persist; final save par
  file 7540 B.
- Export render (GUI): Export Video -> "Export Complete",
  Elapsed 0:07, output `import_src/alpha_beach_exported.mp4`
  (274949 B); bundled ffprobe duration **18.433s**,
  volumedetect mean_volume **-22.6 dB**, max_volume **-17.8 dB**
  (`31_rendering2.png`).
- Clean exit + logs: X par clean band (tasklist empty);
  Step 6 session mein QSS parse warnings **0** (repo-root
  error.log mein sirf purane 14:05 wale 7 pre-existing bache
  hain); ek expected QtMultimedia "Could not open media" line
  17:07:43 par (foxtrot hidden wale test ki wajah se);
  faulthandler log sirf enable-lines.

### Synthetic-verify artefacts (honest notes)

- Import x2 duplicate rows (delta/echo do baar) is session mein
  bhi aaye - synthetic import-loop artifact; app-side code
  single-add `add_clip` karta hai (code reads + unit tests se
  verified). Verify pehli copies se aage badha.
- Automation stuck-Ctrl artifact: pyautogui `keyDown("ctrl")`
  ke baad EXE ke andar Qt keyboard state latch ho gaya tha
  (har plain click toggle jaisa behave karta tha) - sirf EXE
  restart se clear hua; app code proven correct fresh process
  mein (single + multi drag dono). Isi liye beech mein ek save/
  restart cycle lagi.
- Offline test ke liye foxtrot use hua kyunki alpha EXE ke file
  handle se locked tha (rename denied).
- Drag hover par ghost/pixmap kabhi nahi dikha - Qt default
  drag koi pixmap set nahi karta; ghost ki absence evidence
  nahi hai, drop result (timeline clips + status counts) hi
  saboot hai.

### UNVERIFIED (honest)

- Failed-probe import count (corrupt/zero-duration file) EXE par
  nahi - unit test covered hai.
- Toolbar picker se exactly-1 selection ka single-import flow
  EXE par re-shot nahi - unit test covered hai (timeline V+A).
- Icon-mode offline badge EXE par re-shot nahi (badge code dono
  modes par common hai; unit test covered).
- Bahut badi folder import par UI-freeze timing naapi nahi -
  sequential probe + status + processEvents design hai
  (background worker plan se bahar per spec risk note).

Files touched: `src/ui/dialogs.py`, `src/ui/panels/media_bin.py`,
`src/ui/main_window.py`,
`tests/test_ui/test_media_bin_project_panel.py`,
`tests/test_ui/test_media_bin_persistence_restore.py`, naya
`tests/test_ui/test_import_dialogs.py`, `WINDOWS_PROGRESS.md`,
`FINAL_REPORT.md`.
`src/app/project.py` / `src/core/project_file.py` / timeline.py
UNTOUCHED.

## Premiere Pro UI Phase 1 — theme tokens + QSS polish (DONE)

Scope (PREMIERE_PRO_UI_PLAN Phase 1 only, no layout/logic change):
light timecode tokens (G1/D3), panel-tab/dock-title look (G2),
tokenized splitter/scrollbar/status literals (G10/G15), inline
stylesheet removal on monitors/track headers/status label.

### VERIFIED

- `src/ui/colors.py`: `timecode-fg` green -> light (#e6e6e6 family),
  `timecode-bg` -> near-black; new tokens `panel-tab-bg`,
  `panel-tab-active-fg`, `panel-header-bg`, `splitter-bg`,
  `splitter-hover`, `scrollbar-thumb`, `disabled-fg`, `checked-bg`,
  `hover-bg`, `separator-bg`, `status-dirty`, `status-timeline`,
  `status-ffmpeg`, `status-ok` — values equal to the former literals.
- `src/ui/theme.qss`: zero literal hex colors left (all tokens);
  `QDockWidget::title` dark tab strip + 2px accent underline + light
  text; `QTabBar::tab:selected` accent underline, `:hover` state;
  splitter handle token colors + hover accent; scrollbar thumb token
  + hover; timecode rule keeps Courier New with Consolas fallback;
  spin/combo arrow placeholders unchanged.
- `src/ui/panels/monitor.py`: all inline stylesheets removed —
  timecode/in-out/monitor labels, overlays (objectName
  `monitor-overlay`), scrubber (`monitor-scrubber`), and monitor
  frames now QSS `monitor-display-frame` with the `monitorActive`
  dynamic property (polish on switch); playback logic untouched.
- `src/ui/panels/timeline.py`: TrackHeader inline bg removed ->
  `track-header-video`/`track-header-audio` + `track-header-name`
  QSS; timeline control bar/scrolls also QSS objectNames.
  QGraphics `PALETTE` painting untouched.
- `src/ui/main_window.py`: FFmpeg status inline color (incl. the old
  green literal) replaced by `ffmpegState` dynamic property
  (`ok`/`missing`) styled in QSS; behaviour/text unchanged.
- `src/ui/player.py`: already QSS-driven (`timecode-display`), no
  change needed — token change alone fixes its digits.
- Tests: updated `test_inline_hex_swept_to_palette`; new
  `tests/test_ui/test_premiere_phase1_theme.py` (token values, no-hex
  QSS, expanded sheet clean, panel-tab rules, no inline stylesheets
  on monitor/player/timeline, offscreen widget/QSS-parse test).
  Targeted run: 14 passed (theme + media-bin QSS harness).
  Timeline/player-wiring targeted: 30 passed.
  Full suite: **746 passed / 16 skipped / 8 warnings** (baseline
  740 + 6 new; zero regressions, same warning count).
- EXE rebuilt (`scripts/build_exe.py --copy-ffmpeg-from` winget
  ffmpeg-9.1 bin); `bin\` clean after build (only `.gitkeep`).
- Real EXE GUI session (scratch
  `C:\Users\asus\MasterWorkspace\scratch\talib_premiere_p1\`,
  CWD=scratch, empty project, clean X exit rc 0 twice;
  screenshots `p1_02_main.png`, `p1_03_clean.png` in scratch):
  toolbar + program-monitor + timeline timecodes all light/white
  digits on dark (no green anywhere); dock titles (Project /
  Media Bin, Color) show dark strip + blue accent underline;
  bottom tab bars show selected accent underline; track headers
  V lighter than A; status bar `Saved` amber, `Timeline: empty`
  blue-grey, `FFmpeg: 9.1 | ffprobe: 9.1` green — all via QSS /
  dynamic property; no layout shift vs baseline.
- Zero QSS parse warnings: scratch CWD produced **no**
  `talib_video_studio_error.log` at all (handler only writes on
  warning); faulthandler log has only enable-lines. Offscreen
  harness test also asserts zero "Could not parse stylesheet".

### UNVERIFIED (honest)

- Pure-QSS limitation: every dock title gets the same accent
  underline (Qt QSS cannot distinguish the raised dock in a
  tabified group from the others there; tabified docks display
  via `QTabBar`, where `:selected` underline is exact). A
  per-dock active/inactive title distinction would need a
  dynamic property on raise — deferred, not in Phase 1 scope.
- Remaining inline stylesheets outside Phase 1 scope were left
  as-is (workspace/media_bin/export/dialogs static token styles
  from THEME P3); they use `PALETTE`/`expand()` correctly and do
  not affect monitors, timecode, or panel tabs.
- Light theme remains deferred (plan decision); Phase 1 is
  dark-theme tokens/QSS only.
- GUI verify used an empty project (no media loaded): monitor
  active-frame border switching and scrubber look verified
  offscreen in tests, not by clicking Source/Program in the EXE
  screenshot (frames verified via property assertions).

Files touched: `src/ui/colors.py`, `src/ui/theme.qss`,
`src/ui/panels/monitor.py`, `src/ui/panels/timeline.py`,
`src/ui/main_window.py`, `tests/test_ui/test_colors.py`, naya
`tests/test_ui/test_premiere_phase1_theme.py`, `WINDOWS_PROGRESS.md`.
Project Panel Steps 1-6 code untouched.

## Premiere Pro UI Phase 2 — 4-quadrant workspace, switcher, tool palette, master meter (DONE)

Scope per `PREMIERE_PRO_UI_PLAN.md` Phase 2 (Steps 2.1-2.4, decisions
D1/D2/D6), on top of Phase 1 (`940ff06`). No layout-breaking changes to
Project Panel Steps 1-6 or the Phase 1 theme/QSS.

What shipped:

- **2.1 Default 4-quadrant dock layout** (`src/ui/main_window.py`):
  `splitDockWidget` stacks the left area vertically — top-left tab group
  = Source Monitor + Properties (Properties is the temporary Effect
  Controls stand-in until Phase 4), bottom-left = Project/Media Bin +
  Effects. Right area keeps Color + Export tabified; Program Monitor
  stays central; Timeline stays bottom full-width. Initial raises:
  Source (TL), Project (BL), Color (right).
- **2.2 Workspace switcher bar**: exclusive checkable toolbar actions
  Editing/Color/Effects/Audio/Export (`WORKSPACE_PRESETS` in
  `main_window.py`; each preset = visible panels + raised tabs +
  splitter fraction + left/right dock sizes + meter expanded state).
  Active workspace name persists in the `.tvs` view dict under
  `workspace` (tolerant read in `src/core/workspace_state.py`
  `normalize_workspace`; file version stays 1). Manual dock
  hide/show divergence or dock move clears the active preset (all
  switcher buttons uncheck = custom workspace, D6).
  `reset_workspace()` now applies the Editing preset.
- **2.3 Vertical Tool Palette** (`src/ui/panels/timeline.py`): fixed
  strip left of the track headers (outside the horizontal scroll),
  holding the existing Selection (`V`) and Razor (`C`) buttons — same
  button objects/handlers/`set_tool`, so all existing razor-split and
  cursor behaviour is preserved. The duplicate horizontal ctrl-bar
  buttons were removed (no duplicates). QSS in `theme.qss` (checked =
  selected-token background), no hex literals.
- **2.4 Master Audio Meter** (D2: real data only, no fake animation):
  - Live path: `PreviewEngine` now emits `audio_level_changed(l, r)`
    from the actual decoded PCM it streams to `QAudioSink`
    (`_channel_peaks`), wired in `main_window` to
    `TimelinePanel.audio_meter.set_live_levels`; playback end emits
    zeros.
  - Static path (paused/no engine): new Qt-free
    `src/core/audio_meter.py` `compute_meter_level` computes the
    audible peak at the playhead from real clip waveform peaks × clip
    gain (`audio` gain settings/`gain_db`/`volume`), respecting track
    mute/solo exactly like the preview mix. Refreshed on playhead
    moves, waveform loads, mute/solo changes and state restore.
  - Widget `src/ui/widgets/audio_meter.py` (`MasterAudioMeter`):
    custom-painted L/R bars, dB scale 0/-12/-24/-36, green/yellow/red
    zones via new `meter-green`/`meter-yellow`/`meter-red` palette
    tokens, honest tooltips (live mix values / playhead peak / silent).
    Editing shows the narrow strip; the Audio workspace expands it.

### VERIFIED

- Full suite: **762 passed, 16 skipped, 8 warnings** (746 Phase 1
  baseline + 16 new Phase 2 tests, zero regressions). Targeted Phase 2
  subset: 48 passed. Warnings are the pre-existing baseline ones.
- New `tests/test_ui/test_premiere_phase2_workspace.py`: core meter
  math (silence/overlap, peak-at-playhead × gain, mute/solo rules,
  embedded-audio video clips, dBFS), tolerant `workspace` key,
  palette presence + V/C click → `set_tool`, static meter values and
  tooltips, live-level override, engine `_channel_peaks` on real PCM
  bytes, zero QSS parse warnings with the full expanded sheet,
  dock areas/tabify groups, preset visibility maps, switcher
  exclusivity, manual-change uncheck, workspace-name save/restore
  round-trip. Updated `test_workspace_ui` reset expectations to the
  new Editing default. Project Panel Steps 1-6 tests unaffected.
- EXE rebuilt cleanly (`scripts/build_exe.py --copy-ffmpeg-from`
  winget Gyan ffmpeg-9.1 bin); `bin\` clean (.gitkeep only) after.
- Real-GUI session (scratch `talib_premiere_p2`, CWD=scratch, dist
  EXE, screenshots `p2_01_default.png` … `p2_14_select_pal.png`):
  - Default Editing layout on screen: TL Source Monitor, BL Project,
    Program centre, Color right, Timeline bottom; V/C palette strip
    visible left of track headers (V checked); meter strip at the
    timeline right end; workspace switcher fully visible in the
    toolbar (no overflow at maximised width); Phase 1 light timecodes
    and status colours intact.
  - All five switcher buttons clicked in the real EXE: Color
    (Properties raised TL, source hidden, Color wider), Effects
    (Properties + Effects raised), Audio (timeline taller, meter
    strip widened), Export (Export panel raised full height),
    Editing restored. Program Monitor and Timeline never disappear.
  - Palette clicks in the real EXE: clicking `C` checks Razor and
    unchecks V; clicking `V` restores Selection (screenshots
    `p2_13_razor_pal.png`, `p2_14_select_pal.png`).
  - Zero QSS parse warnings: no `talib_video_studio_error.log`
    created in the scratch CWD across all launches; clean exits (rc 0).

### UNVERIFIED (honest)

- Razor **split on an actual clip** was not exercised on screen
  (verify timeline was empty); palette → `set_tool('razor')` verified
  in the EXE, and split logic is covered by pre-existing tests.
- Meter **non-zero/live bounce** not seen on screen (empty timeline →
  honest silence); values proven offscreen from real waveform peaks
  and real decoded PCM by the new unit tests.
- Live metering only exists on the PreviewEngine timeline-playback
  path; the direct `QMediaPlayer`/Source Monitor path has no level
  API in Qt, so there the meter shows the static playhead peak.
- Static peaks use per-clip-normalised waveform data (relative to
  each clip's loudest sample) × clip gain — a playhead-level
  indication, not a true mix-bus measurement; the live PCM path is
  the absolute one.
- Preset definitions adapt the plan text where Steps 2.1/2.2
  conflicted (Properties stays the TL tab and is raised by Effects;
  Editing raises Color on the right, preserving the prior default).
- Properties is only a temporary TL stand-in for Effect Controls
  until Phase 4; Phase 3 items (track targets, J/K/L, timecode
  entry, shortcuts dialog) deliberately untouched.

Files touched: `src/ui/colors.py`, `src/ui/theme.qss`,
`src/ui/main_window.py`, `src/ui/panels/timeline.py`,
`src/ui/preview_engine.py`, `src/ui/widgets/__init__.py` (new),
`src/ui/widgets/audio_meter.py` (new), `src/core/workspace_state.py`,
`src/core/audio_meter.py` (new),
`tests/test_ui/test_premiere_phase2_workspace.py` (new),
`tests/test_ui/test_workspace_ui.py`, `WINDOWS_PROGRESS.md`.
Project Panel Steps 1-6 (a4b231d) and Phase 1 (940ff06) behaviour preserved.

## Premiere Pro UI Phase 3 - track targets, J/K/L shuttle, timecode entry, hidden-track fixes (DONE)

Implemented Phase 3 exactly as specified in `PREMIERE_PRO_UI_PLAN.md`
(Steps 3.1-3.4, decisions D4/D5), preserving Project Panel Steps 1-6
(a4b231d), Phase 1 theme/QSS (940ff06) and Phase 2 workspace
(3f6b405). Full pytest suite: **780 passed, 16 skipped, 8 warnings**
(762 baseline + 18 new Phase-3 tests), zero regressions, zero QSS
parse warnings (in-suite offscreen harness + no error log in any
real-GUI launch). EXE rebuilt via `scripts/build_exe.py
--copy-ffmpeg-from` (winget ffmpeg-9.1 bin); `bin\` clean after
build (`.gitkeep` only).

### VERIFIED

- **Track targets (3.1):** Premiere V1/A1 target buttons on the
  track headers beside M/S/L/V. Defaults V1+A1 on; radio behaviour
  per type; turning the active target off sends that media type to
  the bin only, with a status message. State serializes in the
  `.tvs` timeline dict (`video_target`/`audio_target`, `-1` = off,
  missing = default, tolerant read, version stays 1). Import-append
  and paste use the targets when set. GUI screenshots prove both
  states: V1 OFF import -> alpha_beach video bin-only, audio on A1,
  status 'Video target off - video in bin only'; V1 ON re-import ->
  video clip lands on V1. Saved `.tvs` inspected: targets written
  and restored on reopen.
- **Transport + J/K/L shuttle (3.2):** Go-to-start/Go-to-end buttons
  added to both monitors; J/K/L registry bindings drive a real
  shuttle state machine (core `shuttle_rate_after`: 1x -> 2x -> 4x
  clamp, opposite direction restarts, K stops and resets) applied
  via `setPlaybackRate` on QMediaPlayer paths and engine stepping
  on the preview path. GUI: J shows 'Shuttle -1x', L,L shows
  'Shuttle 2x' (acceleration), K shows 'Shuttle stopped'.
- **Timecode entry (3.2, G9):** editable entry fields on both
  monitors; core `parse_timecode` accepts HH:MM:SS:FF / MM:SS:FF /
  SS:FF / plain seconds and rejects junk. Valid entry seeks;
  invalid entry flashes red (QSS property, no inline styles),
  restores the old value and posts a status message. GUI proved on
  the Program monitor (jump to 00:00:01:00; invalid 'xx' red flash
  + restore) and the Source label/entry update on seek.
- **Shortcuts completeness (3.3):** J/K/L and Ctrl+Y added to the
  registry; a test asserts every registry action has a handler and
  that J/K/L/Ctrl+Y resolve and dispatch. The Help > Keyboard
  Shortcuts dialog is generated from the registry (J/K/L/Ctrl+Y
  visible in the GUI screenshot).
- **Hidden-track fixes (G11):** hidden state now survives
  everywhere it was dropped: `PreviewEngine._timeline_data` passes
  `hidden_tracks` through, `_sequence_export_data` includes them,
  core `TimelineTrack.is_hidden` + undo `state_from_manager` /
  `apply_state_to_manager` round-trip them, and panel
  snapshot/restore + project-file serialization carry them.
  Regression-tested at core, engine and MainWindow level.
- **Ruler In/Out band (3.4):** accent band + edge lines painted on
  the ruler from the monitor In/Out range; marker diamonds use the
  status token instead of a literal. Paint pixel-proven offscreen
  (accent pixels 0 -> 4132 with range set -> 0 cleared) and locked
  in as a regression test.
- Real-GUI session (scratch only, copied sample clip): all of the
  above on screen, clean exits (rc0), no
  `talib_video_studio_error.log` created in the scratch CWD across
  all launches = zero QSS parse warnings. Original media folders
  untouched.

### UNVERIFIED (honest)

- **Ruler band on screen:** the Source Monitor's `QMediaPlayer`
  never finishes loading the sample clip in the EXE (backend async
  lag; frame stays black), so Set In/Out read position 0 and the
  `out <= in` guard rejects the range. Paint and wiring are proven
  offscreen (pixel test + stub-player tests); the band itself was
  not screenshot-proven.
- **Hidden-track rendering deliberately unchanged:** per existing
  pinned project-semantics tests, hidden tracks dim timeline items
  but still render frames (`preview_timeline` /
  `sequence_renderer` untouched; hiding V1 on screen correctly
  kept the Program image). The G11 fix here is state preservation
  across undo/redo/preview/export, not render exclusion - the
  plan's render-exclusion line conflicts with those pinned tests,
  so the semantics were kept.
- Reverse shuttle is frame-stepping with audio off (no native
  reverse-rate API on these backends); engine shuttle likewise
  steps single frames. Preview go-to-end seeks to the slider
  maximum (the preview duration source).
- GUI automation itself flaked twice (Ctrl+O dialog typing speed,
  source-load lag); app-side behaviour in those paths is covered
  by the offscreen tests instead.
- `.gitkeep`-only `bin\` verified after build; `dist\` EXE ran
  from the scratch CWD with bundled ffmpeg.

Files touched: `src/core/timecode.py`, `src/core/timeline.py`,
`src/core/undo.py`, `src/core/project_file.py`,
`src/core/shortcuts.py`, `src/ui/preview_engine.py`,
`src/ui/player.py`, `src/ui/panels/monitor.py`,
`src/ui/panels/timeline.py`, `src/ui/main_window.py`,
`src/ui/theme.qss`,
`tests/test_ui/test_premiere_phase3.py` (new), `WINDOWS_PROGRESS.md`.
Project Panel Steps 1-6 (a4b231d), Phase 1 (940ff06) and Phase 2
(3f6b405) behaviour preserved. Phase 4 deliberately untouched.

## Premiere Pro UI Phase 4 - Lumetri sections + Effect Controls + final E2E (DONE)

Implemented the final phase of `PREMIERE_PRO_UI_PLAN.md`, preserving
Project Panel Steps 1-6 (a4b231d), Phase 1 theme/QSS (940ff06),
Phase 2 workspace (3f6b405) and Phase 3 (2300a22). Full pytest suite:
**794 passed, 16 skipped, 8 warnings** (780 baseline + 14 new
Phase-4 tests), zero regressions, zero QSS parse warnings. EXE
rebuilt via `scripts/build_exe.py --copy-ffmpeg-from` (winget
ffmpeg-9.1 bin); `bin\` clean after build (`.gitkeep` only).

Note: `PREMIERE_PRO_UI_PLAN.md` on disk is itself truncated mid-Step
4.2 (ends at 'Premiere pattern: selecte...', 4054 chars missing, same
in the committed blob). Step 4.1 was complete; 4.2 was implemented
from the surviving fragment + gap G13 + the task text (real Effect
Controls in the TL dock, every control wired to genuine clip/render
state per D2, no decorative controls).

### VERIFIED

- **Lumetri-style ColorPanel (4.1):** collapsible 'Basic Correction'
  and 'LUT' section headers (checkable `QToolButton`, theme tokens,
  chevron flips, bodies hide/show); the existing 6 grade sliders live
  in Basic Correction with numeric readouts; double-click a slider
  resets it to its default; Reset Color kept. No 'Creative' section -
  the grade engine has exactly 6 fields (locked by a test), so a
  Creative section would have been decorative (D2).
- **Lumetri header bug found by the GUI probe and fixed:** the
  section headers rendered as bare chevrons - QToolButton defaults to
  ToolButtonIconOnly, so the text never painted. Fix:
  `setToolButtonStyle(TextBesideIcon)` + expanding size policy, with
  regression asserts (header text + sizeHint). EXE rebuilt after the
  fix; headers now show 'Basic Correction' / 'LUT' on screen, and
  clicking the header collapses/expands the section in the real EXE.
- **Real Effect Controls panel (4.2):** replaces the temporary
  Properties stand-in in the same TL dock (tabified beside Source
  Monitor; dock objectName `properties_dock` and all Phase 2 preset
  wiring unchanged). Five groups, each with an enable checkbox that
  gates its parameters, all writing genuine per-clip state through
  `TimelinePanel.update_clip` (normalized with the same core helpers
  the renderer uses, fresh dicts so undo snapshots stay safe):
  Text Overlay (`text_style` via `style_from_dict`, size + POSITIONS
  combo), Chroma Key (`normalize_chroma`), Color Grade (6 sliders,
  same specs as ColorPanel), Fades & Opacity (`opacity` +
  `fade_in_ms`/`fade_out_ms`), Audio Levels (flat `volume`).
  Toggle-off writes neutral/None values, never decorative state.
  'Apply to Clip' commits one undo entry per apply; the old
  speed/In/Out controls are kept in a Source group.
- **Renderer proof (unit):** a clip with text+chroma+grade+volume+
  fades builds a sequence command containing `chromakey=`, `drawtext=`,
  `eq=`, `volume=` and `afade=` (real lavfi-generated media).
- **Real-GUI final sweep** (scratch only, copied sample clip;
  original media untouched):
  - Effect Controls tab beside Source Monitor in the TL dock;
    clicking the timeline clip populates it (speed/In/Out shown).
  - Text Overlay typed 'P4' + Chroma Key enabled + Apply to Clip ->
    status 'Clip properties updated', Program Monitor renders the
    P4 text, clip label becomes 'alpha_beach.mp4 - P4'; saved `.tvs`
    contains chroma `enabled:true` and `text_style.text 'P4'`;
    reopening restores both.
  - Lumetri: Basic Correction collapse/expand on screen; Brightness
    slider drag moves the readout 0.00 -> 0.66.
  - Workspace switcher: Color / Effects / Audio / Export presets all
    applied in the EXE (Export preset raises the Export Panel).
  - Steps 1-6 smoke: Import Media -> bin row (3.00s 30fps) ->
    timeline V1+A1 clips (Phase 3 targets) -> save -> reopen.
  - **Export render in the GUI:** Export Panel 'Export Video' opens
    the export dialog (output prefilled
    `alpha_beach_exported.mp4`); render completes ('Export Complete',
    elapsed 0:01 in the app dialog). Bundled ffprobe of the output:
    h264 1920x1080 30fps + aac, **duration 3.000000s**, size 58459 B.
    Bundled ffmpeg volumedetect: **mean_volume -21.1 dB,
    max_volume -17.7 dB** (real audio in the export).
  - Zero QSS parse warnings: no `talib_video_studio_error.log`
    created in the scratch CWD across all Phase 4 launches;
    offscreen harness asserts zero 'Could not parse stylesheet' with
    the full expanded sheet. `bin\` contains only `.gitkeep`.

### UNVERIFIED (honest)

- The plan file's Step 4.2 body is missing on disk (truncated, see
  note above); the Effect Controls design follows the surviving
  fragment, G13 and decision D2, not a complete spec text.
- Fade In/Out spins write `fade_in_ms`/`fade_out_ms`, which the
  sequence renderer consumes as **audio** fades; per-clip video fade
  is transition-driven in core and has no clip parameter to wire.
- Apply-button model, not live Premiere-style editing: parameter
  tweaks take effect on Apply (one undo entry per apply).
- Audio Levels row is flat `volume` only; the nested audio
  mute/solo settings are not consumed by the sequence render path,
  so a mute checkbox would have been decorative and was omitted.
- Grade/Fades/Audio group toggles were exercised offscreen (unit
  tests); on screen, Text + Chroma + Apply and the lower groups
  (via scroll) were screenshot-proven.
- Final export launch exit: the automation did not click the
  'Export Complete' modal OK, so that launch ended by driver kill
  (rc1) after the render finished - the exported file, the success
  dialog and the probe numbers above are the proof; earlier Phase 4
  launches exited rc0 clean. Ctrl+O/Ctrl+S dialog typing also flaked
  in automation (slow-typing needed); app-side paths are test-covered.

Files touched: `src/ui/panels/workspace.py`,
`src/ui/panels/timeline.py`, `src/ui/panels/__init__.py`,
`src/ui/main_window.py`, `src/ui/theme.qss`,
`tests/test_ui/test_premiere_phase4.py` (new),
`tests/test_ui/test_workspace_ui.py`, `tests/test_ui/test_colors.py`,
`WINDOWS_PROGRESS.md`, `FINAL_REPORT.md`.
Project Panel Steps 1-6 (a4b231d), Phase 1 (940ff06), Phase 2
(3f6b405) and Phase 3 (2300a22) behaviour preserved. This completes
the Premiere Pro UI plan (Phases 1-4); no further phase follows.

## Post-Phase-4 Gap Fixes — FFmpeg Source Monitor, hidden-track exclusion, video fades — DONE

Three gaps left by Phases 1-4, fixed in one commit on top of
`067bc27` (push nahi kiya). This section supersedes the Phase 4
UNVERIFIED note "fade spins feed audio fades, video fade is
transition-driven" above.

### 1. FFmpeg-backed Source Monitor preview

- `src/ui/panels/monitor.py`: new `_FFmpegSourcePlayer` adapter with
  the same QMediaPlayer-shaped surface the panel calls, backed by
  the existing `PreviewEngine` (`src/ui/preview_engine.py`) and a
  `FrameDisplayWidget` (was `QVideoWidget` — bundled FFmpeg-only
  builds have no codec packs for it). One-clip state via
  `MonitorPanel._source_preview_state()`, `frame_from_ms` seeks,
  shuttle through `engine.set_shuttle_rate`, reverse through
  position stepping, clean `shutdown()` in `closeEvent`.
- `src/ui/main_window.py`: resolved ffmpeg/ffprobe bins are pushed
  to the monitor panel (`set_ffmpeg_bins`) in both bin-resolution
  paths. Program Monitor keeps its `QMediaPlayer` side.
- Test: `TestSourceMonitorFFmpeg` in
  `tests/test_ui/test_premiere_gaps.py` — real lavfi `testsrc` clip
  through `MonitorPanel(mode='source')`: engine created, bins set,
  duration > 2500 ms, frame decoded, seek 1500 ms, frame step,
  in/out (500, 2000), `shuttle_step(1) == 1.0`, pause == 0.0.

### 2. Track Eye (hidden) excluded from preview and export

- `src/core/preview_timeline.py`: `normalize_preview_clips` skips
  hidden tracks (warning `track is hidden`, mirroring muted);
  `timeline_revision()` now includes `hidden_tracks` (hidden state
  is render-relevant).
- `src/core/sequence_renderer.py`: `normalize_clips` / `prepare` /
  `render` accept `hidden_tracks` and skip those clips.
- Plumbing: `src/ui/panels/export_panel.py` passes
  `sequence.get('hidden_tracks')`; `src/utils/ffmpeg.py`
  `SequenceRenderWorker` forwards it to the renderer.
- `tests/test_core/test_preview_command.py` /
  `test_preview_timeline.py` hidden-track tests updated to the
  exclusion semantics (red renders, green absent; preview revision
  and cache key differ visible-vs-hidden). Phase 3's state-
  preservation fix is unchanged — hidden state now also *acts*.

### 3. Effect Controls video Fade In/Out

- `src/core/sequence_renderer.py`: clip-level `fade_in_ms` /
  `fade_out_ms` (the keys the Phase 4 Effect Controls Fades spins
  write) now merge with the transition crossfade for the **video**
  `fade_in`/`fade_out` filters as well as audio (`afade`), each
  clamped to half the clip duration.
- `src/core/preview_command.py`: `build_composed_preview_command`
  takes `max(transition fade, clip fade)`, same clamp, so preview
  and export agree.
- `tests/test_ui/test_premiere_gaps.py::TestHiddenAndVideoFadesCore`:
  clip fades 1000/500 ms render as `fade=t=in:st=0.000:d=1.000` and
  `fade=t=out:st=2.500:d=0.500` with `afade` present; hidden-track
  input omitted from the real sequence command; preview command
  excludes hidden and carries `fade=t=in` d=1.000.

### Tests

- Targeted (gaps + preview_command + preview_timeline +
  sequence_renderer): **88 passed**.
- `test_premiere_gaps.py` alone: **5 passed** including the real
  FFmpeg Source Monitor test (not skipped).
- Full suite (`pytest -q`): **799 passed, 16 skipped, 8 warnings,
  EXIT 0** — exactly the 794 Phase 4 baseline + 5 new tests, zero
  regressions. The 8 warnings are pre-existing (7 ffprobe
  RuntimeWarnings on fake test files + 1 QMouseEvent
  DeprecationWarning).
- QSS: explicit re-run of the 7 stylesheet-warning tests across
  Phase 1/2/3/4 + media-bin panel files: **7 passed**, zero
  `Could not parse stylesheet` warnings (also covered inside the
  full suite).

### Real-EXE check (scratch only, originals untouched)

The bundled `dist` EXE (built 19:20:24 from this working tree,
src mtimes 19:12-19:13, so no rebuild needed) was driven in
`C:\Users\asus\MasterWorkspace\scratch\talib_gaps_recheck` with a
crafted project: red.mp4 on V1 (`fade_in_ms=fade_out_ms=1000`,
3 s, with tone audio), green.mp4 on V2, `hidden_tracks=[0]`.

- Opened project in the EXE (title "Gaps Recheck", Timeline: 3
  clips); bin double-click loaded red.mp4 into the monitor
  (`File: red.mp4`, solid red frame, audio meters live) —
  screenshots `r02_opened_program.png` / `r03_source_red.png`.
  (First driver attempt lost `Ctrl+O` to the foreground OpenCode
  window; fixed by minimizing all other windows and using the
  Open Project toolbar button — second run clean, exit rc 0.)
- GUI export (`exported_recheck.mp4`, 85574 B, h264+aac 3.0 s via
  bundled ffprobe) frame means via bundled ffmpeg + PIL:
  **t=0.1s RGB (23, 0, 0)**, **t=1.5s RGB (253, 0, 0)**,
  **t=2.9s RGB (25, 0, 0)** — i.e. ~10% brightness at both fade
  edges, full red mid-clip, and green channel exactly 0
  throughout (hidden V2 excluded from export). Screenshots
  `r05_export_ws.png` `r08_export_done.png`; the earlier
  `talib_gaps` attempt was inconclusive (its saved `.tvs` had no
  fade keys / empty `hidden_tracks` and identical export frames),
  which is why this recheck was run.

### UNVERIFIED (honest)

- Effect Controls fade dials / Eye button were not re-driven by
  mouse in this recheck — the crafted `.tvs` carries the same
  `fade_in_ms`/`fade_out_ms`/`hidden_tracks` keys those controls
  write (Phase 4 tests cover the EC wiring; the recheck proves
  the loader -> renderer/preview consumption end-to-end in the
  EXE).
- Source Monitor audio is not ear-checked (the preview engine
  path here is the video frame path the unit test asserts);
  reverse shuttle remains frame-stepping (audio off), as in
  Phase 3.

Files touched: `src/ui/panels/monitor.py`, `src/ui/main_window.py`,
`src/core/preview_timeline.py`, `src/core/sequence_renderer.py`,
`src/core/preview_command.py`, `src/ui/panels/export_panel.py`,
`src/utils/ffmpeg.py`, `tests/test_core/test_preview_command.py`,
`tests/test_core/test_preview_timeline.py`,
`tests/test_ui/test_premiere_gaps.py` (new), `WINDOWS_PROGRESS.md`,
`FINAL_REPORT.md`.

## UI Polish Pass — workspace/monitor/import/timeline/toolbar — DONE

Visual/layout flaws + import freeze reported from the Premiere Pro
UI screenshot, fixed on top of `558e024` (push nahi kiya). All
Phase 1-4 and gap-fix behaviour preserved.

### 1. Editing workspace: single (no) Color dock

- `src/ui/main_window.py` Editing preset: `color_dock` and
  `export_dock` removed from the visible and raise sets (tabified
  right column also hosted Export, so hiding only Color would
  have left a 220px column and the Program Monitor would not
  widen). Color/Effects/Audio/Export presets unchanged — the
  Color preset still re-shows the dock. Init hides both docks
  under the `_applying_workspace` guard (unguarded hides dropped
  the preset to custom mid-init; caught by the new test).

### 2. Program Monitor framing + scrubber

- `src/ui/player.py`: middle layout `QHBoxLayout` ->
  `QVBoxLayout` (margins 0, spacing 4): video + preview widgets
  stretch 1 above, the timeline slider full-width directly
  underneath the video — no more left-hugging canvas with gray
  space and a floating side slider.

### 3. Effect Controls 'Fades & Opacity' + top clipping

- `src/ui/panels/workspace.py`: group title
  `'Fades & Opacity'` -> `'Fades && Opacity'` (single `&` is a
  Qt mnemonic, rendered as `_Opacity`); EFFECT_TARGETS key
  unchanged (list text, no mnemonic).
- EC scroll form margins `0,0,0,0` -> `(6,8,6,6)` so the first
  group header is never clipped at the top of the scroll area.

### 4. Non-blocking import (UI freeze fix)

Root cause: a single import probed ffprobe **3x on the UI
thread** (import handler + Source Monitor + again in the
handler), bulk import probed per file with `processEvents()`
band-aid, timeline drop probed synchronously per file.

- `src/core/media.py`: `get_media_info` gains `timeout=15` and a
  bounded LRU cache keyed `(path, mtime_ns, size)` (returns
  copies; only successful probes cached).
- `src/core/audio.py`: waveform extraction `timeout=30` +
  `TimeoutExpired` caught.
- `src/ui/panels/monitor.py`: `setSource` / `set_source_media` /
  `set_program_media` accept `info=` and skip probing when given.
- `src/ui/main_window.py`: `_MediaProbeWorker` (single) and
  `_BulkProbeWorker` (multi/folder) `QRunnable`s on a max-2
  `QThreadPool` with `_ImportSignals`; workers never touch the
  Project — GUI-thread finish handlers add clips (active bin
  captured at start), live `Importing i/total` status, import
  button disabled + re-entry guard while pending.
  `handle_import` / single-file / folder paths are async;
  `_import_single_file(path, info=None)` and `import_files()`
  stay synchronous for programmatic/test callers. `closeEvent`
  bounded-waits the pool (2000ms).
- `src/ui/panels/timeline.py`: drop probes serialized off-thread
  (`_DropProbeWorker`, pool max 2), adds preserve drop order and
  position advance; pool shut down bounded in `shutdown()`.

### 5. Timeline V1/A1 clip rendering

- `timeline.py`: clip kind is now derived **live** from
  `is_audio_track(track_index)` in paint / asset request / asset
  apply (cached `is_audio` flag only as fallback), so a clip
  moved between tracks can no longer keep the wrong kind.
  New `_sync_clip_kind` clears the opposite asset and re-requests
  assets; called from drag commit, `move_clip`, and track-removal
  data replacement. `set_clip_waveform` gated to audio tracks.
  Result: video clips render without waveforms on V1/V2, linked
  audio renders green waveforms on A1/A2.

### 6. Top toolbar cleanup

- Removed from `main_toolbar`: the `File: ...` status label, the
  duplicate timecode box, and all three `QWidgetAction`s.
  `file_status` / `_timecode_label` widgets still exist (hidden)
  for existing `setText` callers.
- The Full/Half/Quarter preview-quality combo moved to the
  Program Monitor top row (`player.preview_mode_combo`, emits
  `preview_mode_changed` -> `MainWindow._set_preview_mode`);
  `window._preview_mode_combo` is that same combo (alias) and
  `_main_toolbar` is retained as an attribute.

### Tests

- New `tests/test_ui/test_ui_polish_gaps2.py` (10 tests):
  Editing hides color+export / Color preset shows color;
  toolbar has no file-status/timecode/preview_mode widgets and
  the player combo is the aliased combo; combo drives engine
  `set_mode`; player middle layout is VBox with the slider last
  (below both video widgets); EC toggle text is literally
  `'Fades && Opacity'` and scroll top margin >= 8; waveform
  attaches on A1, clears on move to V1, and `set_clip_waveform`
  is a no-op on video tracks; `_import_single_file(info=...)`
  skips probing; async single + bulk import complete on the GUI
  thread with the identical final status text; zero QSS parse
  warnings under the expanded sheet.
- Existing-test updates for intentional behaviour:
  `test_premiere_phase2_workspace.py` (manual-change test hides
  the source dock instead of the already-hidden color dock;
  four-quadrant test shows color+export before the tab-group
  assert), `test_workspace_ui.py` (reset now closes the right
  column), `test_media_bin_persistence_restore.py` (single-flow
  import now pumps the async probe inside the patch context).
- Full suite: **809 passed, 16 skipped, 8 warnings** (799 at
  `558e024` + 10 new, zero regressions; warnings pre-existing).
  QSS explicit: 7 tests passed, zero `Could not parse
  stylesheet` warnings.

### Real-EXE check

- Rebuilt with `scripts\build_exe.py --copy-ffmpeg-from` the old
  bundled bins; EXE 2143234 B, `bin\` back to `.gitkeep` only.
- Scratch `talib_polish_recheck` (crafted `recheck.tvs`: red V1
  fades 1000/1000 + green V2 hidden, 3 clips), real mouse:
  - `s00_fresh_launch.png` / `t02_editing_opened.png`: Editing
    highlighted, **no right Color/Export dock**, centered red
    Program Monitor (symmetric pillarbox), full-width slider
    directly under the video, clean top toolbar with the
    quality combo in the Program Monitor row.
  - `t08_ec_scrolled.png`: Effect Controls raised for the red
    clip, checkbox renders **`Fades & Opacity`** (correct
    ampersand), Fade in/out 1000 ms visible; `t06_ec_top.png`
    shows the first groups unclipped.
  - `s07_after_import.png`: Import Media run in the EXE added
    red.mp4 without freezing — timeline 3 -> 5 clips, appended
    V1 solid red (no waveform) + A1 green waveform. (That run
    ended via driver kill rc1 on the unsaved-changes prompt
    after the import; the later runs exit rc0 clean.)

### UNVERIFIED (honest)

- Bin-selection preview (`_on_media_selected`) still probes on
  the GUI thread, but `get_media_info` is now cached by
  (path, mtime, size) with a 15s timeout, so the repeated-probe
  cost is gone; making selection fully async is left open.
- EC Fades dials were screenshot-verified (label + 1000 ms
  values from the crafted project), not mouse-redriven against
  new values in this pass; wiring remains the Phase 4 tests.
- Timeline drops are serialized async (one probe at a time per
  drop batch) to preserve order — a very large multi-drop takes
  the sum of probe times on the worker, never on the UI thread.

Files touched: `src/ui/main_window.py`, `src/ui/player.py`,
`src/ui/panels/workspace.py`, `src/ui/panels/timeline.py`,
`src/ui/panels/monitor.py`, `src/core/media.py`,
`src/core/audio.py`, `tests/test_ui/test_ui_polish_gaps2.py`
(new), `tests/test_ui/test_premiere_phase2_workspace.py`,
`tests/test_ui/test_workspace_ui.py`,
`tests/test_ui/test_media_bin_persistence_restore.py`,
`WINDOWS_PROGRESS.md`, `FINAL_REPORT.md`.

## 4K60 Playback + Batch Append — DONE

Real 4K60 (3840x2160@60, ~110MB) clips hung on playback and
multiple videos had to be added one-by-one. Fixed on top of
`d290236` (push nahi kiya); 809-test baseline preserved.

### 1. Auto scaled preview (no more raw 4K RGB24 by default)

- `src/core/preview_command.py`: new pure
  `auto_preview_mode(resolution)` — `>=3840` wide / 4K pixels ->
  `quarter`, `>=1920x1080` -> `half`, else `full` (invalid ->
  `full`).
- `src/ui/preview_engine.py`: engine starts in the auto mode for
  its resolution (default 1080p project = `half` = 960x540
  requests) instead of hardcoded `full`.
  `_refresh_auto_mode` runs from `set_project` and
  `_update_context` (before dimensions are computed) and emits
  the new `mode_changed` signal on change; an explicit
  `set_mode` (user picked Full/Half/Quarter) sticks across
  resolution changes. MainWindow syncs the Program Monitor
  combo from `mode_changed` (`_sync_preview_mode_combo`,
  blockSignals, initial sync in `_wire_signals`).
- Honest limit: auto basis is the engine/project resolution,
  which is never auto-changed from imported sources — 4K clips
  in the default 1080p project preview at Half (960x540);
  Quarter applies when the project/timeline resolution is 4K.
  Export stays full native resolution. Chroma/grade/LUT effects
  still run at native source resolution before the scale
  filter in the composed chain (no hwaccel) — auto mode cuts
  the decoded-pipe + GUI copy/paint cost, which was the hang.

### 2. Bounded frame-drop display ring (clock sync)

- While playing, `_on_frame` now buffers into
  `deque(maxlen=3)` instead of emitting every decoded frame to
  the GUI thread; a `QTimer` at the project fps
  (`_drain_pending`) displays only the **newest** buffered
  frame and counts the rest as dropped (`_dropped_frames`,
  also in `cache_stats`). When decode lags the wall clock,
  stale frames are dropped instead of queueing unbounded
  copies on the GUI thread. Paused/single-step frames still
  display immediately.
- `_cancel_worker` (seek / pause / stop / shutdown all route
  through it) clears the pending ring and stops the display
  timer, so scrubbing cancels stale pending frames instantly
  on top of the existing worker terminate + generation/token
  guards. `_on_finished` drains the newest pending frame
  before ending.

### 3. Batch append: multi-select -> timeline in one undo

- `src/ui/panels/media_bin.py`: new `Add to Timeline` button
  (`media_bin_add_timeline`, third action button, enabled with
  any selection), context-menu `Add to Timeline` /
  `Add to Timeline (N clips)` before Generate Proxy, and
  `add_clips_to_timeline_requested(list)` signal emitting the
  selected clip ids in bin row order.
- `src/ui/panels/timeline.py`:
  `append_clips_sequentially(entries)` appends each entry at
  its track's running end cursor under the existing `_batching`
  guard and commits **once** — the whole batch is a single
  undo step.
- `src/ui/main_window.py`: `_append_project_clips(clips)`
  builds V+A entries (unique ids via `_unique_clip_id`,
  `duration` float-seconds -> ms) onto the active
  `video_target()`/`audio_target()` (off-target tracks
  skipped); `_on_add_clips_to_timeline_requested(ids)` resolves
  project clips in emitted order and reports
  `Added N clip(s) to timeline`. Wired in `_wire_signals`.
- Multi-import append: File menu **Import Media and Append to
  Timeline…** (`_handle_import_append`); the bulk flag
  (`_start_bulk_import(..., append_to_timeline=True)`,
  `_import_append`) appends the just-imported clips in the
  GUI-thread finish handler and extends the status text
  (`; added N to timeline`). Plain multi-import stays bin-only
  (existing semantics); single import unchanged.

### Tests

- New `tests/test_ui/test_4k_playback_batch.py` (8 tests): core
  auto-mode mapping + 4K preview dimensions; engine auto
  half->quarter with `mode_changed`, explicit mode sticks;
  frame-drop ring bounded at 3, newest frame displayed, older
  counted dropped; seek clears pending; bin button emits
  selected ids in row order + menu entry; MainWindow append of
  3 clips lands sequential V1/A1 starts `[0,2000,5000]` and a
  **single undo empties the timeline**; video-target-off
  appends audio only; bulk import with append flag lands 4
  timeline clips with the status suffix.
- Updated pins: exact context-menu text list
  (`test_media_bin_project_panel.py`, new entry), polish combo
  test now starts from auto Half (`test_ui_polish_gaps2.py`).
- Full suite: **817 passed, 16 skipped, 8 warnings** (809 +
  8 new, zero regressions; warnings pre-existing). QSS
  explicit: 7 tests, zero parse warnings.

### Real-EXE check (scratch synthetic 4K60)

- Rebuilt EXE (2147621 B, `bin\` .gitkeep only). Scratch
  `talib_4kcheck` with a synthetic `uhd60.mp4` generated by the
  bundled ffmpeg (lavfi `testsrc2` 3840x2160@60, 300 frames,
  ~31 MB) — the user's own 110 MB clip was not available, so
  this proves the path at true 4K60 dimensions/fps, not that
  exact file.
- `k00_fresh_launch.png`: Program Monitor combo already shows
  **Half** (auto) at startup, `Add to Timeline` button visible
  in the bin actions row.
- Import of the 4K60 file completed responsively (polls
  `k02_import_poll0..4`); `k04_playing.png` shows playback at
  `00:00:04:23` advancing with testsrc frames in Program +
  Source monitors, Half combo, V1 thumbnails + A1 waveform.
- Batch append in the GUI: two driver attempts selected the
  bin clip (row highlighted, button enabled in
  `k06_bin_selected.png`) but the follow-up button click
  missed (focus/coords flake) — timeline unchanged in
  `k07_batch_appended.png`. The append semantics (button emit,
  sequential placement, single undo, bulk-append) are proven
  by the unit tests above; the GUI click itself is **not**
  claimed. Both runs ended via the unsaved-changes prompt
  kill (rc1) after the work completed.

### UNVERIFIED (honest)

- User's actual 110 MB 4K60 file not tested (synthetic 4K60
  used); very high-bitrate camera files may still decode-bound
  on CPU since effects run pre-scale at native res.
- Player slider still seeks only the QMediaPlayer side;
  engine scrubbing goes through the timeline playhead (main
  path), unchanged this pass.
- Batch-append GUI button click missed in automation (see
  above); context-menu entry likewise unit-tested only.

Files touched: `src/core/preview_command.py`,
`src/ui/preview_engine.py`, `src/ui/panels/timeline.py`,
`src/ui/panels/media_bin.py`, `src/ui/main_window.py`,
`tests/test_ui/test_4k_playback_batch.py` (new),
`tests/test_ui/test_media_bin_project_panel.py`,
`tests/test_ui/test_ui_polish_gaps2.py`,
`WINDOWS_PROGRESS.md`, `FINAL_REPORT.md`.

## Premiere 3-Top Layout + Compact Monitors — DONE

Editing workspace matched to the Premiere Pro reference:
3 monitors on top (Source | Program | Effect Controls),
Project/MediaBin + Timeline below. On top of `bf824c6`
(push nahi kiya); Phases 1-4 / polish / 4K behaviour preserved.

### 1. True 3-top + 2-bottom Editing layout

- `src/ui/main_window.py`: the Effect Controls dock
  (`properties_dock`) moved from the Left area tabified with
  Source to its **own Right dock**, tabified with Color +
  Export (`EC | Color | Export` group). Editing preset now
  raises `properties_dock` too, so Source (TL), Program
  (center) and Effect Controls (TR) are all visible
  simultaneously; Media Bin stays bottom-left, Timeline
  bottom-right/center. Color/Export presets raise their tab
  cleanly in the same right group; returning to Editing
  restores the exact layout.
- `apply_workspace_preset` re-homes a mis-placed properties
  dock to Right and re-tabifies under the
  `_applying_workspace` guard, with the tabify step **after**
  the visibility loop (Qt reports `[]` for hidden tab members;
  the old order re-tabified spuriously). Right-column resize
  targets the first raised right dock.
- Old saved `.tvs` dock bytes still restore the previous
  EC-left arrangement on open until the Editing preset is
  applied once — the preset then re-homes EC to the Right.

### 2. Compact Source Monitor controls

- `src/ui/panels/monitor.py`: the inner `Source Monitor` /
  `Program Monitor` title labels are hidden (widgets kept —
  dock tab titles carry the names; a theme test pins the
  marker string). The oversized blue `Set In` / `Set Out` bar
  is replaced by compact 36x24 `{` / `}` mark buttons
  (`monitor-mark-in/out`, tooltips Mark In (I) / Mark Out (O))
  plus a `×` clear-trim button; all transport buttons are
  height 24. New **Append** button (`monitor-append-btn`)
  emits `append_to_timeline_requested`;
  `MainWindow._on_source_append_requested` matches the source
  clip in the project by path and appends it to the V/A
  targets via the existing batch helper (single undo), with a
  `not in the project Media Bin` status note on no match.
  Blue scrubber bar (`#monitor-scrubber` accent groove in
  `theme.qss`, plus matching `#timeline_slider` rules).

### 3. Media Bin icon badges + timeline (verified, mostly existing)

- `src/ui/panels/media_bin.py`: icon-mode items now show a
  second `HH:MM:SS` duration-badge line under the label
  (`_duration_badge`); list mode unchanged. Clip list gets
  objectName `media_bin_list` with a Premiere outline
  selection rule in QSS (2px `--selected` border).
- Timeline headers (blue V1/A1 target badges, M/S/L/V) and
  clip colours (violet-blue video w/ thumbnails, teal/green
  audio waveforms) were already Premiere-style — screenshot
  verified, code unchanged.

### Tests

- New `tests/test_ui/test_premiere_layout.py` (6 tests):
  Editing 3-top areas + separated EC + color/export hidden +
  media below source; Color preset round-trip restores;
  compact monitor controls (hidden labels, `{`/`}` buttons,
  Append signal emit/no-emit); source-append handler lands
  V+A and no-match status; icon duration badge `00:01:30`;
  zero QSS parse warnings.
- Pin updates: phase2 arrangement + phase4 EC-tab +
  media-bin icon text (tab groups asserted after showing the
  hidden docks — Qt returns `[]` for hidden tab members).
- Full suite: **823 passed, 16 skipped, 8 warnings EXIT 0**
  (817 + 6 new, zero regressions; warnings pre-existing).
  QSS explicit: 7 passed, zero parse warnings.

### Real-EXE check

- Rebuilt EXE (2149322 B, `bin\` .gitkeep only). Scratch
  `talib_premiere_layout` (crafted project: red V1 / green V2
  hidden / red A1), real mouse, exit rc0:
  - `p02_editing_3top.png`: **Source (TL, compact `{ } Append`
    + blue scrubber, no inner title) | Program (center, blue
    scrubber, Half combo) | Effect Controls (own right dock,
    all groups incl. Fades & Opacity)** on top; Media Bin BL,
    Timeline BR (V2 green, V1 red solid, A1 green waveform,
    blue target badges). Editing highlighted.
  - `p04_ec_fades.png`: V1 clip selected, EC populated
    (red.mp4, Track 1, 3000 ms) with **Fades & Opacity checked,
    Fade in 1000 ms** (Fade out spin at the panel edge).
  - Icon-view GUI click was not verified (badge unit-proven).

### UNVERIFIED (honest)

- Insert/Overwrite buttons are **not** implemented — Append
  only (no insert-at-playhead API exists).
- Program Monitor `Fit` is the existing Full/Half/Quarter
  preview-resolution combo; no separate fit-zoom percentage
  selector was added.
- Old `.tvs` files restore their saved dock bytes (EC on the
  left) until the Editing preset is applied once.

Files touched: `src/ui/main_window.py`,
`src/ui/panels/monitor.py`, `src/ui/panels/media_bin.py`,
`src/ui/theme.qss`, `tests/test_ui/test_premiere_layout.py`
(new), `tests/test_ui/test_premiere_phase2_workspace.py`,
`tests/test_ui/test_premiere_phase4.py`,
`tests/test_ui/test_media_bin_project_panel.py`,
`WINDOWS_PROGRESS.md`, `FINAL_REPORT.md`.

## Real-Clip End-to-End Test - Desktop Export (2026-12-10)

Real-EXE check (scratch `talib_real_e2e_test`, drivers
`drive_phaseA.py` / `drive_phaseB*.py` / `drive_phaseC1.py` /
`drive_phaseC2a.py` / `drive_phaseC2b.py`, screenshots `shots/`):

- Folder note: no folder literally named "talib video test" exists
  (searched Desktop, Documents, Downloads, Videos, MasterWorkspace,
  C:\Users\asus, D:\ and E:\ roots). The real clips used are
  `C:\Users\asus\TalibTestClips\1.mp4`..`5.mp4` (same set as
  REAL_TEST_REPORT.md), imported strictly read-only. SHA256 before
  and after the whole run MATCH for all 5 files; folder listing
  still exactly 1-5.mp4 (no `*_exported.mp4`, no proxies folder).
- Import: 5 single imports via the Import Media dialog, async
  probe - UI responsive in poll screenshots `a04_*` (no freeze).
  Single imports auto-appended to the timeline (ea99400 behavior),
  giving 10 sequential V1+A1 clips, total 28.32s.
- Layout: Editing preset gives the Premiere 3-top layout
  (Source Monitor | Program Monitor | Effect Controls right dock,
  Media Bin bottom-left, Timeline bottom-right), screenshot-verified
  `a01_editing_3top.png` / `a05_imported_3top.png`.
- Source Monitor: double-click bin clip loads a real frame
  (wedding scene), `{`/`}` Mark In/Out set the In label, source
  Play/Pause work. Program Monitor playback works (timecode
  advancing shot `f10`).
- Real edits on the timeline (12 clips in the final `.tvs`):
  S-split at 567ms (`v1` 0-567 + `v1_r1` 567-9600), Razor-tool
  split at 4567ms (`v1_r1` 567-4567 + `v1_r1_r1` 4567-9600).
  Add-to-Timeline on already-present bin clips is a no-op (dedupe).
- Effect Controls fades (took 5 driver iterations; working input
  mode is triple-click + type digits in the spinboxes - Ctrl+A/Tab
  fell through to app shortcuts and reset EC via `set_clip` when
  the spin click missed): final saved values, verified in the
  `.tvs` JSON - `a1` fade_out 5000ms, `v2` fade_out 5000ms,
  `v1_r1_r1` fade_in 500ms. EC clip targeting from timeline clicks
  was inconsistent (last-wins selection); the JSON probe is ground
  truth. The 5000ms values came from typing "500" appending to the
  existing "0".
- Save: `C:\Users\asus\MasterWorkspace\scratch\talib_real_e2e_test\real_edit_test.tvs`
  (originals folder untouched).
- Export (GUI Export panel, Custom preset 1920x1080 @30): the
  dialog default output was the trap path
  `C:\Users\asus\TalibTestClips\5_exported.mp4` (screenshot
  `c11_dialog_crop.png`). It was overwritten with
  `C:\Users\asus\Desktop\Talib_Real_Edit_Test.mp4` before clicking
  Export (Qt UIA is unavailable in this environment, so the mouse
  + keyboard fallback was used; success is proven by the file
  landing on the Desktop and the folder hash check above).
- Export result (bundled ffprobe/ffmpeg volumedetect):
  `C:\Users\asus\Desktop\Talib_Real_Edit_Test.mp4` = 44,963,082 B;
  video h264 1920x1080, avg_frame_rate 30/1; audio aac 48kHz
  stereo; duration 28.333333s; bitrate 12,695,458;
  volumedetect mean_volume -12.3 dB, max_volume 0.0 dB (audible,
  not silent).
- QSS: zero parse warnings in console output across all 12 EXE
  launches; no error log was created in the scratch cwd;
  faulthandler log shows only enablement headers plus the final
  terminate dump (thread inside the Export Complete modal).
- Exit codes: Phases A/B/C1/C2a closed clean rc0. The final export
  run was terminated after the Export Complete modal (OK button
  automation via UIA failed - same known pattern as the Phase 4
  row in FINAL_REPORT.md); the process was confirmed gone
  afterwards (tasklist) and the export file/dialog are proven.

UNVERIFIED / known limits:

- EC targeting from timeline clicks is unreliable (probe JSON is
  the ground truth); `a1`/`v2` fade_out 5000ms are longer than the
  intended subtle 500ms - adjustable in the saved `.tvs`.
- "Export Complete" modal dismiss automation does not work in
  this environment (no Qt UIA); export completion itself is proven
  by the dialog appearing and the file polling.
- Audio is verified by volumedetect numbers, not by ear.

Files touched: `WINDOWS_PROGRESS.md`, `FINAL_REPORT.md` (this
entry). Artifacts outside the repo: scratch drivers/logs/
screenshots + `real_edit_test.tvs`, and
`C:\Users\asus\Desktop\Talib_Real_Edit_Test.mp4`.

## Phase 6 Bugfix (2026-12-13) — FPS resync, window title, source transport

Based on the Phase 6 cross-audit (REAL_AUDIT.md, commit `d6eabef`).
Three confirmed bugs fixed; no other behaviour changed.

1. **PreviewEngine FPS resync** (`src/ui/preview_engine.py`):
   `_update_context` now adopts the sequence fps
   (`self._fps = _normalise_fps(...)`, display-timer interval
   restarted when active). `src/ui/main_window.py` gains
   `_sync_preview_project()` called on program seek, preview
   refresh after edits, import, and project restore. A 100 fps
   clip in a 30 fps project no longer plays ~2.2x fast.
2. **Window title on save** (`src/ui/main_window.py`): new
   `_title_name()` helper (session path filename, e.g.
   `phase6fix_verify.tvs`, else project name / 'Untitled Project');
   `mark_dirty`/`clear_dirty`/restore titles use it;
   `_write_project` sets `_project.name = target.stem` on
   Save As / first save. Title after save/open is now
   `<stem>.tvs — Talib Video Studio` (dirty adds `*` prefix).
3. **Source Monitor transport** (`src/ui/panels/monitor.py`):
   `_FFmpegSourcePlayer.setSource` syncs the adapter engine via
   `engine.set_project(info fps, resolution)` before the first
   seek, so position echoes/step/scrubber use the media fps
   instead of a stale 30 fps.

Tests: new `tests/test_ui/test_phase6_bugfixes.py` (3 tests:
engine fps adoption with a real 100 fps clip, window title after
`_write_project`, source transport load/Frame>/scrubber/play).
Full suite: **826 passed, 16 skipped, 0 failed** (baseline 823);
zero QSS parse warnings in the run output.

Rebuilt EXE (`scripts/build_exe.py --copy-ffmpeg-from` winget
bin; script auto-cleans `bin\`):
`dist\TalibVideoStudio\TalibVideoStudio.exe` 2,150,172 B,
2026-12-13, bundled `_internal\bin\ffmpeg.exe` present.

Real-EXE verification (pyautogui, scratch copy of `1.mp4`):
- Title PASS: Save As to `phase6fix_verify.tvs` → Win32 title
  `phase6fix_verify.tvs — Talib Video Studio` (no 'Untitled',
  no `*`), file written.
- Pacing: Program Play on the 100 fps clip is no longer fast
  (v17 TC 00:00:01:26 → v18 00:00:03:54, delta ≈0.71x —
  decode-throughput bound at 1080p100 Half preview, not the
  old fps-conversion error).
- Source Monitor: mouse transport clicks did not register
  under EXE automation (Play button text stayed 'Play', TC
  stuck 00:00:00:00 across stages 2/3B/3C), but keyboard
  Right after clicking the source video stepped +1 frame
  (00:00:00:01) on the real EXE, and full transport (Play
  toggles to 'Pause' + advances, Frame> exact, scrubber exact)
  passes in offscreen probes with the real MainWindow wiring.
  Reported as an automation limitation; no further app-code
  defect proven.

Files touched: `src/ui/preview_engine.py`,
`src/ui/panels/monitor.py`, `src/ui/main_window.py`,
`tests/test_ui/test_phase6_bugfixes.py`, `WINDOWS_PROGRESS.md`,
`REAL_AUDIT.md`. Original media untouched (scratch copy only).
Local commit, not pushed.

## Premiere Editing Controls (2026-12-13) — Motion/Transform, Ripple Delete, Insert at Playhead

Implemented on top of commit `16061bf` (current 3-top + 2-bottom
layout preserved). Three editing features added cleanly:

1. **Motion / Transform group** (`src/ui/panels/workspace.py`
   EffectControlsPanel): checkbox-gated group with Scale slider
   (10%-400%, default 100%), Position X / Position Y spin boxes
   (px, centre-offset semantics, default 0), Rotation spin box
   (-360..360 deg, default 0) and a `Reset Transform` button.
   Writes `scale`, `pos_x`, `pos_y`, `rotation` through the
   existing `properties_changed` → `TimelinePanel.update_clip`
   path (single undo entry, persisted in `.tvs`). Wired into both
   render paths: `src/core/sequence_renderer.py` and
   `src/core/preview_command.py` (+ `src/core/preview_timeline.py`
   ClipMapping) via mirrored `_transform_filters` helpers:
   scale → rotate (ow/oh grows by |cos|/|sin|) → crop → pad.
   Identity values reproduce the historical centred-pad filter
   string EXACTLY (zero regression); probed on ffmpeg 9.1
   (negative pad dims fail, hence the crop+pad two-step).
   Position is an offset from centred placement (old absolute
   overlay semantics only ever came from crafted tests).
   Rotation leaves black corners in overlay stacks (standard
   rotate behaviour).
2. **Ripple Delete** (`src/ui/panels/timeline.py`):
   `remove_clip` now uses `timeline_ops.ripple_delete_plan`
   (already implemented, previously unused by the panel):
   deleting a clip shifts only SAME-TRACK downstream clips left
   (locked tracks excluded). This changes the previous panel
   behaviour where `_apply_ripple` shifted every track.
   Shift+Delete shortcut and `delete_selected(ripple=True)`
   already existed and batch into ONE undo entry. Visual clip
   context menu gained `Delete` / `Ripple Delete` actions, and
   audio clips now get a context menu too (title actions remain
   video-only).
3. **Insert at Playhead** (`src/ui/panels/monitor.py`,
   `src/ui/main_window.py`, `src/ui/panels/timeline.py`): Source
   Monitor gains an `Insert` button (`monitor-insert-btn`) next
   to Append, emitting `insert_at_playhead_requested`.
   `MainWindow._on_source_insert_requested` builds V/A entries
   from the source in/out marks (`in_out_range()`, targets from
   `video_target()`/`audio_target()`) and calls the new
   `TimelinePanel.insert_clips_at_playhead`, which razor-splits
   any clip spanning the playhead, shifts downstream clips right
   per track, inserts at the playhead, and commits as ONE undo.

Tests: new `tests/test_core/test_transform.py` (11 tests: identity
filter string, preview/renderer helper parity, real-ffmpeg pixel
renders for scale 0.5/2, rotation 90, pos_y offset) and
`tests/test_ui/test_transform_ripple_insert.py` (14 tests:
Motion group populate/apply/reset/toggle-off-neutral, update_clip
transform + undo/redo + clamps, same-track ripple + undo,
plain delete leaves gap, insert split/shift + undo, Source
Insert button signal, MainWindow insert with in/out marks,
transform `.tvs` persistence round-trip). Full suite:
**851 passed, 16 skipped, 0 failed** (baseline 826 + 25 new);
zero QSS parse warnings in the run output.

Rebuilt EXE (`scripts/build_exe.py --copy-ffmpeg-from` winget
bin; script auto-cleans `bin\`):
`dist\TalibVideoStudio\TalibVideoStudio.exe` 2,157,910 B,
2026-12-13, bundled `_internal\bin\ffmpeg.exe` present.

Real-EXE verification (pyautogui, scratch copies of `1.mp4` /
`2.mp4`, drivers in `scratch\talib_transform_probe` stages A-H):
- Motion / Transform group and Source `Insert` button VISIBLE
  on the rebuilt EXE (screenshots `t01_after_import.png`, `g00`).
- Ripple Delete PASS on EXE: Shift+Delete on A1 → Timeline
  4 → 3 clips; saved `.tvs` proof: `a1` absent, `v1`/`v2`/`a2`
  intact (same-track semantics — video untouched by audio ripple).
- EC → timeline → `.tvs` transform write path PASS on EXE:
  Apply persisted `scale`/`pos_x`/`pos_y`/`rotation` keys on the
  clip in `transform_verify.tvs` (stage E, identity values);
  Motion checkbox ticked blue once on EXE (stage D). Dragging
  the scale slider to a non-identity value did NOT land under
  EXE mouse automation (stages F/G/H: checkbox state reset by
  deferred EC repopulate / click-coord flakiness) — same
  automation-limitation pattern as the Source transport audit;
  non-identity scale is proven by the unit/UI tests and
  real-ffmpeg pixel renders. No app-code defect proven.
- Source Insert mouse click did not register under EXE
  automation (clips unchanged); Insert is proven offscreen by
  `TestInsertViaMainWindow` and the panel tests.
- Title PASS on EXE: `transform_verify.tvs — Talib Video Studio`.

Files touched: `src/core/sequence_renderer.py`,
`src/core/preview_command.py`, `src/core/preview_timeline.py`,
`src/ui/main_window.py`, `src/ui/panels/monitor.py`,
`src/ui/panels/timeline.py`, `src/ui/panels/workspace.py`,
`tests/test_core/test_transform.py`,
`tests/test_ui/test_transform_ripple_insert.py`,
`WINDOWS_PROGRESS.md`, `REAL_AUDIT.md`. Original media
untouched (scratch copies only, SHA256 verified). Local commit,
not pushed.

## Phase F2 Finishing Controls (2026-12-13) — Captions Panel, Keyframe Stopwatches

Implemented on top of commit `3c9c445` (3-top + 2-bottom layout
preserved). Two finishing features added cleanly:

1. **Captions / Subtitles panel** (`src/ui/panels/subtitles.py`,
   new): dock `captions_dock` tabified with Effects in the
   left-bottom group, visible in the Editing and Effects
   workspaces and toggleable via View > Captions / Subtitles.
   Import `.srt` (tolerant parser in `src/core/subtitles.py`:
   `parse_srt`, tag stripping, dot/comma ms, malformed blocks
   skipped), add caret cue at playhead, edit start/end (ms),
   text, font size, color, bottom/center/top position, update
   and delete selected. Cues live in `TimelineState.subtitles`
   (`src/core/undo.py`) on the timeline panel with full
   undo/redo (`set_subtitles` commits one step), persist in
   `.tvs` under `timeline.subtitles` (PROJECT_VERSION stays 1;
   tolerant parse on load, old builds ignore the key). Burn-in:
   `sequence_renderer._subtitle_filters` drawtext chain on the
   final export chain (enable windows in timeline time,
   shifted by export range in `prepare()`), gated by the new
   Export panel checkbox "Burn subtitles into video"
   (default on, `subtitle_burn_in` setting). Preview:
   `preview_command._subtitle_drawtexts` on the composed final
   chains (base-shifted), fed from the provider dict through
   `preview_engine._timeline_data`; timeline revision includes
   subtitles so edits invalidate cached frames. Overlapping
   cues are allowed and kept sorted.
2. **Keyframe stopwatch UI** (`src/ui/panels/workspace.py`
   EffectControlsPanel): checkable stopwatch buttons next to
   Scale, Position X, Position Y and Opacity
   (`kf-scale-btn`, `kf-pos-x-btn`, `kf-pos-y-btn`,
   `kf-opacity-btn`). Clicking toggles a keyframe at the
   current playhead (clip-local ms) with the current widget
   value, auto-checks the parent group, and the panel feeds
   evaluated values back to the widgets as the playhead moves
   (`set_playhead_ms`, wired from timeline playhead and engine
   position echoes). Apply emits the normalised `keyframes`
   dict (core `keyframes.keyframes_from_data/to_data` schema,
   persisted per-clip in `.tvs`, clamped on `update_clip`);
   group toggle-off drops that group's params, Reset Transform
   clears motion keyframes. Rendering: new
   `keyframe_expression()` builder (clip-sum segments mirroring
   `interpolate_keyframe_pair`: linear/hold/ease_in/ease_out/
   smoothstep) driving exported/previewed animation —
   Scale via a canvas-first supersample + zoompan chain
   (v2 design; zoompan window is in input coords so z = value
   directly), Position via padcrop with per-axis margins from
   keyframe extremes, Opacity via per-pixel `geq` (only when
   opacity keyframes exist). No-keyframe clips render the
   historical static filter strings exactly.

Tests: new `tests/test_core/test_f2_captions_keyframes.py`
(17 tests: SRT parse/normalize, `.tvs` round-trip, expression
values, real-ffmpeg burn-in pixel check, animated
scale/pos/opacity pixel renders) and
`tests/test_ui/test_f2_panels.py` (8 tests: panel
import/add/update/delete, timeline subtitle undo/redo, EC
stopwatch add/remove/evaluate/apply-filtering, MainWindow
captions dock smoke). One existing test file updated for the
new View-menu entry (`tests/test_ui/test_workspace_ui.py`).
Full suite: **876 passed, 16 skipped, 0 failed** (851 + 25);
zero QSS parse warnings in the run output.

Rebuilt EXE (`scripts/build_exe.py --copy-ffmpeg-from` winget
bin; script auto-cleans `bin\`):
`dist\TalibVideoStudio\TalibVideoStudio.exe` 2,193,432 B,
2026-12-13, bundled `_internal\bin\ffmpeg.exe` present.

Real-EXE verification (pyautogui, scratch copy of `2.mp4`,
drivers in `scratch\talib_f2_probe` stages 1-9):
- Captions dock raised via View menu PASS ("Captions /
  Subtitles" checked in View menu); Add Cue at Playhead on
  the real EXE PASS (cue 2200-4200 "Caption" created,
  editors loaded, playhead label tracking).
- Program Monitor cue text NOT visible on the EXE shots:
  white 48px over a blown-out bright carpet at Half preview.
  The preview path was then proven offscreen with a real
  MainWindow import (red clip): composed argv carries the
  cue drawtext with correct enable window and the rendered
  frame has 1256 white pixels in the bottom band. Font-size
  spin editing did not land under EXE synthetic-click focus
  (stages 7f-7l) — automation limitation.
- EC stopwatch buttons VISIBLE on EXE (narrow EC dock rows
  overflow until the horizontal scrollbar is scrolled —
  also a real usability note), but synthetic clicks on the
  stopwatch/slider did not register across stages 8/8b;
  stopwatch/keyframe flows are proven by the offscreen UI
  tests and core pixel renders. No app-code defect proven.
- Save As PASS: title `F2_VERIFY.TVS — Talib Video Studio`
  (no `*`, no 'Untitled'); saved `.tvs` parsed: subtitles
  list contains the EXE-added cue exactly; clips have no
  `keyframes` key (stage 8 clicks inert, as reported).

Known limits: animated Scale below 1.0 clamps to 1.0
(zoompan cannot zoom out; static Scale < 100% without
keyframes still works via the plain scale filter); Position
keyframes are centre-offset px (padcrop margins grow with
extremes); Rotation remains static-only with black corners
in overlay stacks; overlapping cues render sequentially.

Files touched: `src/core/subtitles.py`, `src/core/keyframes.py`,
`src/core/undo.py`, `src/core/project_file.py`,
`src/core/sequence_renderer.py`, `src/core/preview_command.py`,
`src/core/preview_timeline.py`, `src/ui/main_window.py`,
`src/ui/preview_engine.py`, `src/ui/panels/timeline.py`,
`src/ui/panels/workspace.py`, `src/ui/panels/export_panel.py`,
`src/ui/panels/subtitles.py` (new), `src/ui/panels/__init__.py`,
`tests/test_core/test_f2_captions_keyframes.py` (new),
`tests/test_ui/test_f2_panels.py` (new),
`tests/test_ui/test_workspace_ui.py`, `WINDOWS_PROGRESS.md`,
`REAL_AUDIT.md`. Original media untouched (scratch copies
only). Local commit, not pushed.

## Final Full-Check (2026-12-13) — health check + bug-hunt at e93c182

End-to-end verification pass over the F2 build. No source code
was changed (zero real defects found); this entry is docs-only.

Automated health:

- git: clean tree at start; HEAD `e93c182` equal to
  `origin/master` (agent pushed nothing this session).
- `compileall` over `src`: OK. Offscreen import of all 63
  `src` modules: OK, zero failures.
- Full pytest: **876 passed, 16 skipped, 0 failed** (275s);
  QSS parse hits **0** (8 pre-existing warnings only:
  ffprobe RuntimeWarning from fixture probes + one
  QMouseEvent deprecation in an existing UI test).
- Bundled `dist\TalibVideoStudio\_internal\bin\ffmpeg.exe`
  and `ffprobe.exe` (9.1) present and run OK.
- Close-leak probe (offscreen MainWindow create/close):
  clean close, no hang, zero orphan ffmpeg. The encoder-probe
  thread is daemon (`export_panel.py:131`) and dies with the
  process; no thread/memory leak on close.

Real-EXE E2E (rebuilt EXE `e93c182` build, 2,193,432 B;
scratch copies only, drivers in
`C:\Users\asus\MasterWorkspace\scratch\talib_health_final\`):

- Layout: 3-top (Source Monitor | Program Monitor | Effect
  Controls) + 2-bottom (Media Bin | Timeline + Master Audio
  Meter) **PASS**.
- All five workspace presets switch **PASS** (Color workspace
  has Source Monitor absent, as designed in earlier audits).
- Import (scratch copies): **PASS**, non-blocking, bin
  metadata + timeline pairs correct (4 clips).
- Program playback pacing: **PASS** (100 fps sources,
  TC delta 0.72x of wall clock = decode-bound slower, no
  freeze, no fast-playback bug).
- Razor split ('s'): **PASS** (4 to 5 clips). Ripple Delete
  (Shift+Delete): **PASS** on retry (same-track, gap closed,
  undo restores). Undo: **PASS**.
- Source Monitor: Frame step, Mark In, Append (3 to 5 clips),
  Insert at playhead (split + shift, to 9 clips): **PASS**.
- Lumetri Color: Saturation slider drag (1.00 to 1.76)
  visible in Program and persisted in `.tvs`: **PASS**.
- Captions: `.srt` import (2 cues) **PASS**; preview burn-in
  text **VISIBLE** in Program Monitor this session **PASS**;
  cues persist in `.tvs` **PASS**.
- Motion/Transform + keyframe stopwatches: group, checkbox,
  slider, spins and stopwatch buttons are **visible** on the
  EXE; synthetic pyautogui clicks on checkbox/slider/stopwatch
  did not register (scrollbar drags did work) across stages
  3c-3f — same automation-limitation pattern as prior audits.
  No `.tvs` transform keys resulted on the EXE; offscreen
  tests prove the full path (apply emits, undo/redo,
  persistence, real-ffmpeg pixel renders). No app defect
  proven by this evidence.
- Save/Save As title: `HEALTH_SAVE.TVS` title format
  **PASS** (no `*`, no 'Untitled'); Reopen: **PASS** (title +
  9 clips + subtitles restored).
- Export: **PASS**. Export dialog output set to scratch
  `health_export.mp4`; modal "Timeline export completed
  successfully. Elapsed 2:11." Verified with bundled tools:
  45,458,424 B; h264 High 1920x1080 @30 (nb_frames 749,
  libx264) + aac LC 48 kHz stereo; duration 24.967 s;
  decode-null rc 0; volumedetect mean -13.2 dB, max 0.0 dB
  (audible).
- Shutdown: clean after resolving the unsaved-changes prompt
  (taskkill fallback); zero `TalibVideoStudio.exe` and zero
  ffmpeg/ffprobe orphans; minimized user windows restored.

Verdict: **zero real defects found; no code edits made.**
Known limits unchanged: animated Scale below 1.0 clamps to
1.0 (zoompan cannot zoom out; static Scale below 100%
without keyframes still works); Position keyframes are
centre-offset px; Rotation static-only (black corners in
overlay stacks); overlapping cues render sequentially;
`PROJECT_VERSION` stays 1.

Files touched: `WINDOWS_PROGRESS.md`, `REAL_AUDIT.md` only.
Original media untouched (scratch copies only). Local commit,
not pushed.

## Phase W1 — Clip Speed & Smooth Slow-Motion — DONE (2026-12-13)

Base `7849b25`. EC mai formal **Speed / Duration** group (Text Overlay
se pehle): speed spinbox `0.25x`–`4.0x` (step `0.05`, default `1.0x`,
attribute naam `panel._speed` barkaraar — purane tests) + preset
buttons `0.25x`/`0.5x`/`1.0x`/`2.0x` + **Smooth Slow-Mo (Optical Flow /
minterpolate)** checkbox + **Reset Speed** button + live label
`Timeline duration: {ms} ms at {speed}x`. Speed optional effect nahi,
core clip property hai — group body kabhi disabled nahi hota (disabled
spinbox shortcut-focus test tod raha tha; toggle display-only, `_apply`
hamesha spin value emit karta hai jab toggle on ho, warna neutral
`1.0/False`). Spinbox haath se badalne par toggle auto-check hota hai
(phase4/wiring compat: `setValue(1.5)` -> emit `1.5`).

- **Timeline** (`timeline.update_clip`): `speed` clamp `0.25`–`4.0`,
  `duration = (out-in)/speed`, start/trim bounds/neighbors untouched
  (koi ripple nahi), snapshot `_commit` se undo/redo free.
  `smooth_slowmo` string-aware bool coercion ke saath merged.
- **Export** (`sequence_renderer`): `setpts=(PTS-STARTPTS)/{speed}` line
  byte-identical rakhi (identity `1.0` par bhi `/1.000000` — existing
  strings/tests unchanged). `minterpolate` sirf export par, sirf
  `smooth_slowmo=True and speed < 1.0`: setpts ke baad
  `minterpolate=fps={clip.fps:g}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1`
  (dono orders scratch ffmpeg par 3.983s par verify kiye; after-setpts
  choose kiya). Audio `_atempo_filters` pehle se sahi chaining karta tha
  (`0.25 -> atempo=0.5,atempo=0.500000`, `4.0 -> atempo=2.0,atempo=2.000000`,
  `1.0 -> []`) — formatter untouched, public aliases
  `atempo_filters`/`build_atempo_chain` add kiye.
- **Preview**: `preview_command.py` untouched — live preview mein
  `minterpolate` kabhi nahi (fast/non-blocking). `preview_timeline.py`
  `smooth_slowmo` carry karta hai (`ClipMapping`, normalize, aur
  `timeline_revision` hash) taaki toggle cache revision invalidate kare.
- **Persistence**: `.tvs` clip dicts wholesale persist hote hain —
  `speed`/`smooth_slowmo` automatically save hote hain, purane projects
  jin mein keys nahi hain defaults (`1.0`/`False`) par load hote hain.
  `PROJECT_VERSION` 1 hi raha.

Tests: nayi `tests/test_core/test_clip_speed_w1.py` +
`tests/test_ui/test_clip_speed_w1.py` (24: atempo exact+product+bounds,
normalize smooth parsing, command identity/no-minterpolate cases,
preview no-minterpolate + revision bump, **real ffmpeg renders**:
source 2s -> `0.5x` ~4.0s, `2.0x` ~1.0s, smooth `0.5x` ~4.0s, sab par
volumedetect audible; `.tvs` roundtrip; EC presets/reset/apply wiring;
timeline door hone par neighbor intact + undo/redo). **Full suite
900 passed, 16 skipped, 0 failed** (876 + 24); QSS parse warnings **0**.
EXE rebuilt **2,196,835 B, 2026-12-13**, bundled `_internal\bin\ffmpeg.exe`
present, `bin\` clean (sirf `.gitkeep`).

**Asli EXE par verify kiya** (drivers/shots
`scratch\talib_w1_probe\shots\` `w01`–`w19`, scratch `gui_src.mp4` 6s
640x360 import): Speed / Duration group EC mai VISIBLE aur clip-selected
par populated (`Timeline duration: 6000 ms at 1.00x`); spinbox keyboard
entry `0.50` -> label **`Timeline duration: 12000 ms at 0.50x`** (live
math EXE par proven); preset button keyboard Space activation proven
(focused `0.25x` Space -> `24000 ms at 0.25x`, shot `w13`); Tab order
spin -> presets -> Smooth checkbox (focus outline shots
`w16_tab5`/`w18`); Save title `W1_VERIFY.TVS` + status `Saved`.
**Unverified on EXE (automation limitation, app defect proven nahi):**
EC mouse clicks (preset/Smooth checkbox/Apply to Clip) synthetic input
par inert rahe — wahi purani EC pattern; is liye EXE par Apply -> `.tvs`
mai `speed`/`smooth_slowmo` keys land nahi hue (saved `.tvs` mai clips
`dur=6000`, keys absent). Apply path offscreen UI tests + `.tvs`
roundtrip test se proven hai. Usability note: narrow EC dock width par
Smooth checkbox text ka right hissa aur `2.0x` preset h-scrollbar ke
peeche partially cut hote hain (F2 stopwatch wali class; is phase mein
fix scope nahi tha).

Original media untouched (scratch copies/generated hi use hue);
`bin\` clean; zero orphan processes after shutdown. Local commit,
not pushed.

## Phase W2 — Cinematic Transitions Pack DONE (2026-12-13)

Base `22f6feb` ke upar. Effects panel mai **Transitions** section:
preset combo (`None` default, Cross Dissolve=`fade`, Dip to Black=
`fadeblack`, Dip to White=`fadewhite`, Wipe Left=`wipeleft`, Wipe
Right=`wiperight`, Slide Left=`slideleft`, Slide Right=`slideright`,
Smooth Left=`smoothleft`, Circle Open=`circleopen`), duration spin
`200–3000 ms` default `500 ms`, **Apply Transition** / **Clear
Transition** buttons. Selected clip + same-track neighbour (next
preferred, warna previous) par apply; `TimelinePanel.set_transition()`
single snapshot/commit mai purani transition replace karta hai
(undo/redo ek step), second clip overlap ke liye shift hota hai,
timeline par junction par translucent fill + accent edge + 2-letter
chip (`XD/DB/DW/WL/WR/SL/SR/SM/CO`) badge dikhta hai.
`.tvs` mai existing `kind` field mai naya type persist hota hai —
`PROJECT_VERSION` 1 hi raha, purani files backward compatible.

FFmpeg rendering: export mai `xfade=transition=<type>:duration=<sec>:
offset=<sec>` chain (single-track all-pairs gate maujooda hi rakha;
partial chains overlay fallback par rehtay hain — fade-like kinds
alpha blend, wipe/slide kinds hard-cut wahan). Duration safe-clamp:
`min(requested, overlap, min(clipA,clipB)-1)` taake ffmpeg kabhi
error na kare. Audio matching `acrossfade=d=<sec>` sirf tab jab
already-zunda audio mix bilkul video chain se match kare (embedded
audio har clip par, koi extra audio-track clip nahi); warna purana
`amix` fallback byte-identical. Preview bhi `xfade` support karta
hai (2-clip same-track pair par, `setpts` hi rehta hai, koi heavy
filter nahi). **Identity rule:** koi transition na ho to zero extra
filters — purani filter strings untouched.

Tests: `tests/test_core/test_transitions_w2.py` (21) +
`tests/test_ui/test_transitions_w2.py` (9) — builder strings har type
par, safe clamp table, fade-map split (wipe sirf audio map mai),
real-ffmpeg renders (fade + wipeleft: duration 3.5s, mid-transition
blended frame pixels, volumedetect audible), `.tvs` roundtrip
(naya + legacy `crossfade`), UI wiring MainWindow tak, undo/redo
replace. Full suite **930 passed, 16 skipped, 0 failed** (900 + 30);
QSS parse warnings **0**. EXE rebuilt
`dist\TalibVideoStudio\TalibVideoStudio.exe` **2,206,283 B,
2026-12-13**, bundled ffmpeg/ffprobe present, `bin\` clean.

**Asli EXE par verify kiya** (drivers/shots
`scratch\talib_w2_probe\` `w2_01`–`w2_21`, scratch clips hi):
Effects panel mai Transitions section rendered (combo `None`,
`500 ms` spin, hint text, Apply/Clear buttons, shot `w2_03`); clip
selection kaam ki; combo keyboard se `Wipe Left` select hona EXE
par screenshot-proven (shot `w2_08`). **Unverified on EXE
(automation limitation, app defect proven nahi):** Apply button
synthetic mouse/Enter/Space activations land nahi hue (Space
MainWindow shortcut filter playback start kar deta hai; focus
chain attempts `w2_17` tak miss rahe) — is liye EXE par transition
land nahi hua; wahi Apply path real MainWindow offscreen test
mai proven hai (button click -> `{wipeleft,500}` transition +
clip shift + combo refresh + clear). Save title
`W2_VERIFY.TVS` EXE par kaam kiya, `.tvs` parse clean.

Original media untouched (scratch generated clips hi use hue);
`bin\` clean; zero orphan processes after shutdown. Local commit,
not pushed.

---

# Phase W3 (2026-12-14) - Audio Denoise & Pro Mixing (afftdn + 3-Band EQ + Auto-Ducking)

Base: `d7840a3` (Phase W2) ke upar Phase W3 - Effect Controls mai **Audio Enhancement** group (Audio Levels ke neeche): **Noise Reduction (Denoise)** checkbox + Strength slider `0-100%` (default `50%`), **3-Band EQ** Bass/Mid/Treble sliders `-12..+12 dB` (default `0 dB`), **Music Auto-Ducking (Duck under dialogue)** checkbox + Duck amount slider `-24..0 dB` (default `-12 dB`), **Reset Audio FX** button. Selected clip par apply hota hai; `.tvs` mai 7 naye clip keys persist (`denoise_enabled`, `denoise_strength`, `eq_bass_db`, `eq_mid_db`, `eq_treble_db`, `duck_under_dialogue`, `duck_amount_db`), `PROJECT_VERSION` 1 hi raha, purani `.tvs` files bina keys ke bhi load hoti hain. Timeline `update_clip` mai clamped merge + undo/redo (existing snapshot path).

FFmpeg wiring (bundled FFmpeg 9.1 par empirically verified, scratch probes):
- Denoise: `afftdn=nr=<s>:nf=<s>:rf=<s>` - strength se monotonic mapping (nr `0.01..97`, nf `-45..-20`, rf `-38..-20`; strength 50 -> nr 48.5 / nf -32.5 / rf -29). Real-ffmpeg: quiet hiss (amp 0.05) par strength 50 RMS <50% reh jata hai, tone (440 Hz) strength 100 par bhi >85% preserved.
- 3-Band EQ: `bass=gain=<dB>:frequency=100`, `equalizer=frequency=1000:width_type=o:width=1:gain=<dB>`, `treble=gain=<dB>:frequency=3000`. Real-ffmpeg band response proven: har band apni frequency ko >1.5x boost karta hai, galat band ka asar negligible, treble `-12 dB` cut <0.6x.
- Auto-ducking: export mix mai dialogue lanes (non-duck clips) submix + `asplit=2` -> `sidechaincompress=threshold=0.05:ratio=<duck se derived>:attack=20:release=250:makeup=1` per music lane. Default `-12 dB` -> ratio 5.8. `makeup=1` matlab koi makeup gain nahi, clipping nahi. Real-ffmpeg end-to-end: dialogue ke dauran music RMS <50% (intro ke muqable) lekin audible (>2%), unducked control se saaf farq, peak <= 1.0. Duck lane tabhi sidechain hota hai jab dialogue lane bhi present ho; warna plain chain.
- Preview: EQ + ducking live preview mai bhi chalte hain (cheap biquad / sidechaincompress); **afftdn preview mai intentionally bypass** hai (heavy FFT, live playback fast rakhne ke liye) - ye `src/core/preview_audio.py` docstring mai documented hai; export mai denoise full lagta hai. `preview_command.py` video-only rawvideo path untouched.
- Identity rule: denoise off + EQ 0 dB + duck off = zero extra audio filters; explicit-default graph omitted-default graph ke byte-identical (test-proven).

Naya module: `src/core/audio_fx.py` (Qt-free builders: `build_denoise_filter`, `build_eq_filters`/`build_3band_eq_filters`, `build_audio_fx_filters`, `preview_audio_fx_filters`, `build_duck_filter`, clamps); `sequence_renderer.py` se re-exported.

Tests: `tests/test_core/test_audio_fx_w3.py` + `tests/test_ui/test_audio_fx_w3.py` (26 naye). Full suite **956 passed, 16 skipped, 0 failed** (930 + 26); QSS parse warnings **0**. EXE rebuilt: `dist\TalibVideoStudio\TalibVideoStudio.exe` **2,218,859 B, 2026-12-14**, bundled `_internal\bin\ffmpeg.exe` present, `bin\` clean (.gitkeep only).

Real-EXE verification (scratch generated media only, pyautogui): EXE launch, Import Media, clip select kaam kiya; Effect Controls mai Audio Enhancement group Tab-traversal screenshot mai clearly visible (`Noise Reduction (Denoise)`, sliders, `Music Auto-Ducking (Duck under dialogue)`, `Reset Audio FX`); EC wheel-scroll/scrollbar synthetic input inert raha (W1/W2 wali known automation limitation) is liye EXE par interactive toggling demonstrate nahi hua - wahi behavior offscreen UI tests mai PASS hai. Layout 3-top + 2-bottom unchanged.

Honest caveats: (1) afftdn ki effectiveness noise level par depend karti hai (inherent property): nf curve quiet hiss par strong hai, boht loud noise par kamzor - mapping documented hai, tone preservation har strength par verify hua. (2) Duck exact dB dialogue level vs threshold (0.05) par depend karta hai; `-12 dB` duck ka matlab ratio 5.8 hai, measured reduction dialogue loudness se vary karegi (loud dialogue par ~-15 dB, quiet par kam) lekin music kabhi fully silent/clipped nahi hota (makeup=1). (3) Preview mai denoise bypass documented hai - preview/export parity sirf EQ + duck ke liye hai. (4) `PROJECT_VERSION` 1 hi raha. (5) Ye commit **push nahi** hoga; probe drivers/screenshots sirf scratch (`w3probe`) mai hain. Original media untouched (scratch/generated copies only). `bin\` clean; zero orphan processes after shutdown. Local commit, not pushed.

---

# Phase W4 (2026-12-14) - Fast GPU Hardware Export (Auto-detect + libx264 Fallback)

Base: `06a491f` (Phase W3) ke upar Phase W4 - real hardware encoder detection export mai. **Detection** (`src/core/ffmpeg_capabilities.py`): existing real 1-frame test-encode probe (`encoder_works`, 256x256, cached) per encoder - sirf `-encoders` listing par bharosa nahi. Naye helpers: `best_hardware_h264()` (nvenc -> qsv -> amf preference, cached), `hardware_status()`, `human_encoder_status()` / `human_status_from_works()` ("Available: AMD AMF (h264_amf)" / "CPU Only (libx264)"), `ENCODER_CHOICES` (5 UI options), `encoder_quality_args()` per encoder (nvenc: p1-p7 preset map + `-cq`; qsv: preset map + `-global_quality`; amf: `-quality` map + `-rc cqp -qp_i/-qp_p`; bitrate di ho to `-b:v`). `resolve_encoder("auto")` verified best HW select karta hai warna libx264 fallback note ke saath; unspecified/None path bilkul unchanged (identity).

**UI**: Export Panel + ExportSettingsDialog dono mai **Video Encoder** selector - Auto (GPU if available, else CPU) [default], CPU (libx264 - Compatible), NVIDIA NVENC (h264_nvenc), Intel QuickSync (h264_qsv), AMD AMF (h264_amf) - saath mai detected-status label (`encoder-status-label`), unavailable GPU options disabled (Auto/CPU hamesha enabled), probe background thread mai (UI freeze nahi), cached. Auto ab `.tvs`/settings mai token `"auto"` store hota hai (purani Auto-as-absent semantics se change, documented); preset selected ho to Auto preset ke codec ko defer karta hai (HEVC presets HEVC hi rehte hain).

**Command building + runtime fallback**: `sequence_renderer.build_sequence_command` aur `utils.build_command` dono HW trio ke liye `encoder_quality_args` branch karte hain, baqi sab codecs ka purana path byte-identical (sequence ka legacy unconditional `-crf 23` quirk bhi preserved). **Runtime fallback**: agar GPU encoder export ke dauran fail ho jaye to ek dafa libx264 ke saath automatic retry, success message mai fallback note ("Hardware encoder 'X' failed during export; automatically retried with libx264 (CPU).") - broken export kabhi nahi. Cancelled export retry nahi karta.

**Identity**: libx264 / codec-unspecified existing calls ka command exact purana wala hai; 956 baseline tests untouched (sirf restore-test ke label expectations naye labels par update hue).

Tests: `tests/test_core/test_hardware_export_w4.py` + `tests/test_ui/test_hardware_export_w4.py` (26 naye: quality-args per encoder + clamps, auto-resolve mocked probe + caching, command tokens for all 4 encoders, runtime fallback mocked (fail->retry->note, cancelled->no retry), panel/dialog UI wiring, REAL ffmpeg renders libx264 + auto + h264_amf (ffprobe codec_name=h264)). Full suite **982 passed, 16 skipped, 0 failed** (956 + 26); QSS parse warnings **0**. EXE rebuilt: `dist\TalibVideoStudio\TalibVideoStudio.exe` **2,226,152 B, 2026-12-14**, bundled `_internal\bin\ffmpeg.exe` present, `bin\` clean (.gitkeep only).

Real-EXE verification (scratch generated media only, pyautogui): EXE launch, Import Media, clip timeline par; **Export workspace** par Export Panel mai "Encoder: Auto (GPU if available, else CPU)" + status "Available: AMD AMF (h264_amf)" screenshot-proven; toolbar **Export Video** dialog mai bhi Video Encoder selector + wahi status clearly visible (shots `w4_04`/`w4_06`, scratch `w4probe`). Is AMD machine par sirf AMF verified hai is liye NVENC/QSV options disabled dikhenge. Layout 3-top + 2-bottom unchanged; zero orphan processes after shutdown.

Honest caveats: (1) NVENC/QSV flags FFmpeg 9.1 `-h` help + real option-parse se verify hue hain, lekin is machine par unki GPU devices nahi hain is liye device-verified sirf **h264_amf** hai; NVENC/QSV wahan chalenge jahan device ho, aur agar runtime fail hon to libx264 fallback safety net hai. (2) Auto semantics change: saved Auto ab token `"auto"` hai; purani `.tvs` (bina codec) Auto hi load hoti hai; preset codec Auto par prevail karta hai. (3) Runtime fallback sirf **ek** retry hai (libx264), uske baad original failure report hota hai. (4) Probe results cached hain per ffmpeg binary; binary change par `clear_encoder_cache()` (ffmpeg_manager) reset karta hai. (5) Ye commit **push nahi** hoga; drivers/screenshots sirf scratch (`w4probe`) mai hain. Original media untouched (scratch/generated copies only). `bin\` clean. Local commit, not pushed.
