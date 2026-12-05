# M9.1 Progress — Windows Usability Fixes

Scope: M9.1 only. No M10 work. Local commits allowed, GitHub push disabled.
Baseline: tag `m9-rc1-safe`. Windows runtime status is marked per item;
Linux GUI tests run offscreen (`QT_QPA_PLATFORM=offscreen`).

## Wave 1 — Timeline playhead drag + clip hit-test (2026-12-03, DONE)

**Bugs covered:** #1 (playhead not draggable, ruler seek) and #2 (clips not
selectable/movable).

**Root causes found:**
- `TimelineView` had no `mouseMoveEvent`/`mouseReleaseEvent`, so a ruler press
  seeked once and dragging did nothing (`src/ui/panels/timeline.py`).
- Hit-test precedence bug: press sought whenever `y <= RULER_HEIGHT (30)` or no
  clip was hit, but track-0 clips lived at scene y=5 — the top 25 px of V2
  clips was swallowed by the "ruler" band, so V2 clip drags broke.
- No ruler was drawn at all; the band was invisible to users.

**Changes:**
- `src/core/timeline_ops.py`: new Qt-free helpers `resolve_press_action()`,
  `scrub_position_ms()`, `clip_scene_y()` (+ unit tests, run without PySide6).
- `src/ui/panels/timeline.py`:
  - Press routing via `resolve_press_action`: a clip under the cursor always
    wins outside the ruler band; ruler band and empty lanes scrub.
  - Scrubbing: press starts scrub (with `clearSelection` to keep the
    click-empty-to-deselect UX), `mouseMoveEvent` keeps seeking while the
    button is down, `mouseReleaseEvent` ends it.
  - Clips now start below the ruler band: all 9 `setPos` sites and both
    `track_from_y` call sites use `clip_scene_y(track, height, LANE_TOP_OFFSET)`
    with `LANE_TOP_OFFSET = RULER_HEIGHT + 5`; clips and track headers now align.
  - Real ruler drawn in `drawForeground` (`_draw_ruler`): adaptive tick step,
    labels, minor ticks, band border.

**Tests:**
- `tests/test_core/test_m9_1_fixes.py` — 10 Qt-free unit tests (press routing,
  clip scene y round-trip, scrub snapping/quantization). All pass WITHOUT
  PySide6.
- `tests/test_ui/test_m9_1_timeline_mouse.py` — 6 QTest mouse-event tests
  (ruler drag scrub, clip select without seek, clip move, edge trim, clip-y
  below ruler, ruler render smoke). **All 6 PASS offscreen** after installing
  PySide6 6.12.1 + system libs (`libva2 libva-drm2 libegl1 libgl1
  libxkbcommon0 libdrm2 libgbm1 libasound2t64`).
- Full suite final: **491 tests, OK, 0 skipped** (baseline before wave:
  475 tests, OK, 21 skipped; delta = 16 new tests, all green offscreen).

**Status:** Linux offscreen fully verified (Qt-free + QTest + full suite,
including a real offscreen export via the pre-existing export-panel test).
Windows runtime: **unverified** (user to re-test on Windows build).

## Wave 2 — Slider value labels + live preview proof (2026-12-03, DONE)

**Bug covered:** #3 (sliders "don't work" and show no value).

**Root cause confirmed:** wiring was already correct (sliders →
`export_settings_changed` → preview refresh + export filters). What was
missing: no value readout next to any slider.

**Changes (`src/ui/panels/export_panel.py` only):**
- Every slider row now has a live value label: Speed "1.4x", Volume "150%",
  Brightness/Vibrance/Warmth/Tint "+25"/"-30", Contrast/Saturation/Similarity/
  Blend/Scale "130%".
- `slider_row()` helper creates label + auto-updates on `valueChanged`;
  readouts tracked in `self._slider_readouts`. Speed/Volume rows migrated to
  the same helper (single code path).

**Preview actually changes (user condition):** chain verified end-to-end —
slider `valueChanged` → `export_settings_changed` → MainWindow
`_refresh_preview_after_edit` → `preview_engine.invalidate_cache()` +
`seek(playhead)`. Pinned by
`TestSliderPreviewRefresh.test_slider_change_refreshes_preview_engine`.

**Tests:**
- `tests/test_ui/test_m9_1_wave2_sliders.py` — 7 tests (labels for all 11
  sliders, settings flow + signal, programmatic label update, preview-refresh
  chain). **7/7 PASS offscreen.**
- Full suite: **498 tests, OK, 0 skipped.**

**Status:** Linux offscreen verified. Windows runtime: **unverified**.
Wave 1 `timeline.py` untouched.

## Wave 3 — Single export code path (2026-12-03, DONE)

**Bug covered:** #4 (no progress bar / Cancel on the toolbar export path) —
by removing the duplicate path entirely.

**Root cause:** two independent export implementations existed —
`ExportPanel._start_export` (progress bar, Cancel, status labels) and
`MainWindow.handle_export` (status-bar text only, no Cancel, own worker
management). The toolbar entry used the bare one.

**Changes (`src/ui/main_window.py`, `-110` lines of duplication):**
- `handle_export` now only gathers trim range + output dialog, merges with
  panel settings, sets the resolved `input_path` **after**
  `merge_export_settings` (the merge carries only output_path/preset keys
  from the dialog), then delegates: `panel.set_export_settings()` +
  `panel._start_export()`. Trim keys are dropped afterwards so later panel
  exports render the full clip.
- Deleted the duplicate worker/guard/completion code
  (`_export_thread`, `_clear_export_thread`, `_export_finished`,
  `_last_output_path`) and the now-unused imports.
- Toolbar buttons follow the shared path via `export_started` /
  `export_completed`; `closeEvent` shuts down the panel only.
- `tests/test_ui/test_wiring.py`: stale static assertion
  (`"SequenceRenderWorker("`) updated to the unified-path marker.

**Tests:**
- `tests/test_ui/test_m9_1_wave3_export_unified.py` — 1 end-to-end test:
  toolbar `handle_export` runs through the panel, produces a real file
  offscreen, leaves no own worker, re-enables buttons, drops trim keys.
  **PASS.** (Debugging notes: queued `finished_export` requires mocks to
  cover all wait loops; the panel's provider is the wiring-time bound
  method, so the test uses a real `_media_path` instead of stubbing.)
- Full suite: **499 tests, OK, 0 skipped.**

**Status:** Linux offscreen verified. Windows runtime: **unverified**.
Wave 1 `timeline.py` untouched.

## Wave 5 — Preview OverflowError root cause + fix (2026-12-03, DONE)

**Bug covered:** #6b (`preview_engine.py:366 OverflowError` from
`position_changed.emit`). Bug #6a (`GraphicsView::dragLeaveEvent` warning) is
**deferred** — its fix lives in `TimelineView` (`timeline.py`), which is
frozen until Wave 1 is verified on Windows.

**Root cause (reproduced in a test before fixing):**
`position_changed = Signal(int)` is a 32-bit C++ int. `_emit_position`
emits `ms_from_frame(frame, fps)` unbounded; a huge frame index (e.g. 10**9)
produces ms = 33,333,333,333 → shiboken raises
`OverflowError: Value ... exceeds limits of type [signed] "i"` (with
wraparound to -1026405035 on some paths). Tiny/garbage fps passes the old
`> 0` guards (`set_project` / `_timeline_data`), multiplying frames into the
overflow range (e.g. fps 0.001 → frame 86000 → 2.15e9 ms).

**Changes (`src/ui/preview_engine.py` only):**
- `_normalise_fps()` helper: finite, 1.0–240.0, else fallback — used in
  `__init__`, `set_project`, `_timeline_data`.
- `_emit_position()` clamps the emitted ms to `2147483647` (int32 max).

**Tests:**
- `tests/test_ui/test_m9_1_wave5_preview.py` — 5 tests; the clamp test
  **reproduced the exact OverflowError before the fix** and passes after.
  **5/5 PASS offscreen.**
- Full suite: **504 tests, OK, 0 skipped.**

**Status:** Linux offscreen verified. Windows runtime: **unverified**.
Wave 1 `timeline.py` untouched.

## Wave 4 — Thumbnail aspect ratio + density (2026-12-03, DONE)

**Bug covered:** #5 (V1 clip thumbnails stretched and blocky).

**Root cause:** `VisualClipItem.paint` stretched every 96×54 pixmap into a
tile of arbitrary aspect (`QRectF(pixmap.rect())` as source), and only 3
thumbnails were generated per clip regardless of clip width.

**Changes:**
- `src/core/timeline_ops.py`: new Qt-free helpers `thumbnail_layout()`
  (count = clip-width/80 clamped 3..16, thumb width clamped 96..240) and
  `thumbnail_source_rect()` (centre-crop of the source frame to the tile
  aspect — drawing can no longer distort frames).
- `src/ui/panels/timeline.py` (thumbnail code only; Wave 1 code untouched):
  `paint()` draws each pixmap through the aspect-preserving source crop;
  `_ensure_assets()` requests count/width/height from `thumbnail_layout()`
  (height = width × 9/16). Disk cache already keys on clip width, so zooming
  regenerates at the right density.

**Tests:**
- `tests/test_core/test_m9_1_wave4_thumbs.py` — 7 Qt-free tests (layout
  bounds, crop math incl. degenerate dims). All pass WITHOUT PySide6.
- `tests/test_ui/test_m9_1_wave4_paint_smoke.py` — 2 offscreen paint tests
  (thumbnail band actually painted; no-thumbnail path). PASS.
- Full suite: **513 tests, OK, 0 skipped.**

**Status:** Linux offscreen verified. Windows runtime: **unverified**.
Wave 1 code untouched.

## Wave 6 — dragLeaveEvent fix, bug #6a (2026-12-03, DONE)

**Bug covered:** #6a (`GraphicsView::dragLeaveEvent: drag leave received
before drag enter` warning in logs).

**Root cause:** `TimelineView` accepted drops and handled
enter/move/drop, but had no `dragLeaveEvent` override; when a media-bin
`QDrag` (media_bin.py:136) is cancelled mid-flight, Qt delivers a leave
without a matching enter and logs the warning.

**Changes (`src/ui/panels/timeline.py`, add-only — no Wave 1 logic touched):**
- `TimelineView.dragLeaveEvent` override that accepts the event, silencing
  the warning without affecting drop handling.

**Tests:**
- `tests/test_ui/test_m9_1_dragleave.py` — a leave event dispatched without
  a prior enter is accepted. **PASS offscreen.**
- Full suite at that time: **514 tests, OK, 0 skipped.**

**Status:** Linux offscreen verified. Windows runtime: **unverified**.

## M9.1 wrap-up

All six reported Windows bugs are now addressed in code: #1/#2 (Wave 1),
#3 (Wave 2), #4 (Wave 3), #5 (Wave 4), #6a (Wave 6), #6b (Wave 5).
Remaining: **manual Windows verification of every wave** (each section above
is marked unverified) — test on the Windows build with the tag `m9-rc1-safe`
as rollback. **M10 not started** (user instruction). Local commits only; no
push.

## Windows verification update (2026-12-05)

Fresh copy installed at
`C:\Users\asus\MasterWorkspace\projects\Talib-Video-Studio-main` with Python
3.12 and PySide6 6.12.1. The real GUI launches. The FFmpeg 9.1 `drawtext`
font crash is fixed by resolving an explicit system font file. Full suite:
**515 tests, 0 failures, 20 skipped** (POSIX-only fake-binary tests skipped on
Windows). Details: `docs/WINDOWS_FIXES.md`. The earlier "unverified" notes
above are retained as historical M9.1 status.
