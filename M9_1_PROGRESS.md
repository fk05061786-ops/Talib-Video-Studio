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
