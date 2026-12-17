# Premium UI — Phase 0 Discovery Report

> **Status: DISCOVERY ONLY — no `src/` code was modified.**
> Safety observed: `main` and tag `m9-rc1-safe` untouched, `origin/windows-work`
> not merged, no `git commit` / `git push` run, Phase 1/2 not started.
> Awaiting approval before any implementation.

## 0. Git state (verified 2026-12-17)

| Item | Value |
|---|---|
| Branch | `main` (tracking `origin/main`, working tree clean before this report) |
| HEAD | `9bf769d24c3692149a9a19f044c6bc92db43a8b5` — "Update Talib Video Studio to latest working build" |
| Remote | `origin` = `https://github.com/fk05061786-ops/Talib-Video-Studio.git` (fetch/push) |
| Tag `m9-rc1-safe` | `e967bc13388ed75ce20fee335c3abda7d976be03` ("feat: complete Talib Video Studio M0-M9 release candidate") — **not moved** |
| `origin/windows-work` | tip `d82cdb3` — **not merged, not fetched into local work** |
| Other remote branches seen | `origin/m9-1-fixes`, `origin/master` |

This report is the only file added in Phase 0 (`docs/PREMIUM_UI_DISCOVERY_REPORT.md`, uncommitted).

---

## 1. Current UI architecture

### 1.1 Entry point and theme loading

- `src/main.py:284` `main()` → FFmpeg detect → `QApplication` →
  loads `src/ui/theme.qss`, runs `colors.expand()` (token substitution),
  replaces `__SPIN_UP__`/`__SPIN_DOWN__` placeholders with absolute PNG paths,
  `app.setStyleSheet(sheet)` (`src/main.py:317-330`), sets app icon, shows `MainWindow`.
- `ExitCleaner.cleanup_finished` bridges `MainWindow.cleanup_finished` → `app.quit` (`src/main.py:341-343`).

### 1.2 `MainWindow` — the monolith (`src/ui/main_window.py`, 3,468 lines)

`MainWindow(QMainWindow)` at `src/ui/main_window.py:286`. Key sections:

| Section | Location | Notes |
|---|---|---|
| `__init__` | `:298` | Builds `Project`, `Session`, thread pools (`_ImportSignals`, `_ProxySignals`), `PreviewEngine`, then `_setup_ui()` + `_wire_signals()` + `_install_shortcuts()` |
| `_setup_ui` | `:356` | Toolbar, central splitter, all docks, status bar |
| `_build_menu_bar` | `:628` | File / Edit / View / Workspace / Help |
| Workspace presets + save/restore | `:734-999` | `WORKSPACE_PRESETS`, `workspace_state()`, `apply_workspace_state()`, `save_workspace()`/`restore_workspace()`/`reset_workspace()` |
| `_wire_signals` | `:1103` | All panel↔window↔engine wiring (see §1.6) |
| Project build/restore | `:2675`, `:2840` | Embeds `workspace_state()` in document `view`; reapplies on open |

Window sizing: minimum 900×600, initial size 88% of the primary screen (`src/ui/main_window.py:360-367`).

### 1.3 Toolbars and menus

- **One toolbar only**: `QToolBar("Main")`, objectName `main_toolbar`, non-movable
  (`src/ui/main_window.py:414-481`). Text-only `QAction`s (no icons anywhere in the
  toolbar/menu actions — verified: the only `QIcon` uses are media-bin thumbnails and
  message-box icons): Import Media, Open, Save, Undo, Redo, Generate Proxy,
  Use Proxy Media (checkable), Configure FFmpeg, Export Video (disabled until ready).
- **Workspace switcher** lives *in that same toolbar*: exclusive `QActionGroup`
  (`src/ui/main_window.py:457-479`) with checkable actions
  Editing / Color / Effects / Audio / Export → `apply_workspace_preset(name)`.
- **Hidden legacy widgets kept alive on purpose** (`src/ui/main_window.py:443-455`):
  `file_status` and `_timecode_label` are hidden because existing `setText` callers
  write to them; the preview-resolution combo was moved into the Program Monitor.
  ⚠️ Any premium redesign must keep these objects functional, not delete them blindly.
- **Menus** (`_build_menu_bar`, `src/ui/main_window.py:628-707`):
  File (import×3, open/save/save-as, proxy×2, FFmpeg config, export),
  Edit (undo/redo-alt, Copy/Paste/Duplicate/Delete, markers M/Shift+M/Ctrl+M),
  View (7 checkable panel-visibility actions synced both ways with dock
  `visibilityChanged`), Workspace (Save / Restore / Reset to Default),
  Help (Keyboard Shortcuts, About).
- **Status bar**: permanent widgets `timeline-status`, `ffmpeg-status` (+ dirty indicator).

### 1.4 Central area and docks

Central widget is a **vertical `QSplitter`** (`workspace-splitter`,
`src/ui/main_window.py:493-502`, stretch 3:2, children not collapsible):

1. **Program Monitor** = `VideoPlayerWidget` (`src/ui/player.py:42`) — *not* a dock.
   Top transport row (goto/step/play/pause/stop, timecode label + editable entry,
   Full/Half/Quarter preview combo, Fullscreen), video/preview surface, scrubber,
   bottom trim row (current/total time, trim status, Set In/Out/Clear).
2. **Timeline** = `TimelinePanel` (see §1.5).

**Seven `QDockWidget`s** (all Movable | Floatable | Closable, min-width 220, max 640,
created by the `dock()` factory at `src/ui/main_window.py:507-520`):

| Dock objectName | Widget | Area | Tab group |
|---|---|---|---|
| `source_monitor_dock` | `MonitorPanel(mode="source")` | Left (top) | — (split vertically with media bin) |
| `media_bin_dock` | `MediaBinPanel` | Left (bottom) | + `effects_dock`, + `captions_dock` |
| `effects_dock` | `EffectsPanel` | Left | tabified into media bin |
| `captions_dock` | `CaptionsPanel` | Left | tabified into effects |
| `properties_dock` | `EffectControlsPanel` | Right | + `color_dock`, + `export_dock` |
| `color_dock` | `ColorPanel` | Right | tabified into properties |
| `export_dock` | `ExportPanel` | Right | tabified into color |

Default ("editing") preset: Color and Export docks hidden so the Program Monitor keeps
full center width (`src/ui/main_window.py:601-609`); initial dock sizes 320/300 horizontal,
300/260 vertical.

### 1.5 Panels (`src/ui/panels/`)

All panels derive from `BasePanel` (`base_panel.py:14` — trivial `setup_ui` /
`connect_signals` contract; constructors call both). `panels/__init__.py` exports:
`MediaBinPanel`, `MonitorPanel`, `TimelinePanel`, `ExportPanel`, `EffectsPanel`,
`EffectControlsPanel`, `PropertiesPanel` (alias use), `ColorPanel`, `CaptionsPanel`.

| Panel | File (lines) | Role / notable internal chrome |
|---|---|---|
| `MediaBinPanel` | `media_bin.py` (1,251) | Project bins + clip list, search/sort/icon-size, details frame; several inline `setStyleSheet(expand(...))` calls |
| `MonitorPanel` | `monitor.py` (994) | Source monitor (locked-source in main window): SOURCE overlay, timecode entry, `{`/`}` mark buttons, scrubber, Append/Insert |
| `TimelinePanel` | `timeline.py` (3,380) | Control bar (40px, inside a `QScrollArea`) with timecode, undo/redo, Snap/Ripple/Xfade/+V/+A/Rename/Marker/height/zoom; 40px vertical **tool palette** (Select `V`, Razor `C`) *outside* the scroll area; track headers (V2,V1,A1,A2) + `QGraphicsView` scene; `MasterAudioMeter` strip on the right, also outside scroll |
| `EffectsPanel` / `EffectControlsPanel` / `ColorPanel` | `workspace.py` (1,229) | Effect/transition pickers; per-clip FX groups (`effect-group` frames, `fxToggle` checkboxes); Lumetri-style collapsible sections (`lumetri-section`) |
| `ExportPanel` | `export_panel.py` (936) | Encoder/preset/subtitle-burn-in/grade/chroma/proxy frames (`panel-container`), primary Export button, progress frame |
| `CaptionsPanel` | `subtitles.py` (300) | Cue list + start/end/text/font/color/position editors |

Dialogs live in `src/ui/dialogs.py` (Import, Export Settings, FFmpeg Settings,
Clip Properties). Shared widget: `MasterAudioMeter` (`src/ui/widgets/audio_meter.py`).

### 1.6 Signals (must not change names/signatures in a visual redesign)

Declared signals inventory (panel/engine → consumers in `_wire_signals`,
`src/ui/main_window.py:1103-1336`):

- **TimelinePanel**: `clip_added/moved/trimmed( dict,int,int )`, `clip_title_changed`,
  `clip_razored(str,list)`, `clip_selected(dict)`, `clip_removed(str)`,
  `transition_added/removed`, `undo_state_changed(bool,bool)`, `playhead_moved(int)`,
  `track_mute/solo/lock/visibility_changed`, `track_target_changed(str,int)`,
  `subtitles_changed(list)`.
- **MonitorPanel**: `append_to_timeline_requested`, `insert_at_playhead_requested`,
  `in_point_set/out_point_set(int)`, `playhead_position(int)`, `monitor_switched(str)`,
  `message_requested(str)`.
- **VideoPlayerWidget** (Program): `trim_changed(int,int)`, `message_requested`,
  `preview_mode_changed(str)`.
- **PreviewEngine**: `frame_ready`, `job_finished`, `no_audio`, `position_changed`,
  `error(str)`, `playing_changed(bool)`, `mode_changed(str)`, `audio_level_changed(float,float)`.
- **MediaBinPanel**: `clip_selected`, `clip_dropped`, bin/clip intent signals
  (`bin_created`, `rename_bin_requested`, … `reveal_clip_requested`).
- **workspace panels**: `effect_requested`, `transition_apply/clear_requested`,
  `properties_changed(dict)`, `grade_changed(dict)`, `lut_path_changed(str)`.
- **ExportPanel**: `export_settings_changed`, `export_started/progress/completed`,
  `proxy_requested`. **CaptionsPanel**: `cues_changed(list)`.
- **MainWindow**: `cleanup_finished()`; internal `_ImportSignals` / `_ProxySignals`
  for worker threads.

Two-way playhead sync: `monitor.playhead_position → timeline.set_playhead` and
`timeline.playhead_moved → monitor.set_position + _update_timecode +
_sync_program_preview + properties/captions heads`.

### 1.7 Workspace save / restore

- **Presets**: 5 named presets in `WORKSPACE_PRESETS` (`src/ui/main_window.py:734-783`)
  — `editing`, `color`, `effects`, `audio`, `export` — each with visible-dock set,
  raise order, central `splitter_frac`, `meter_expanded`, and horizontal dock sizes.
  Manual dock move/hide diverging from the preset drops the name to "custom" (D6)
  via `_on_dock_visibility_changed` / `_on_dock_location_changed`.
- **Serialize** (`workspace_state()`, `:899-909`): `saveState()` bytes →
  base64 (`encode_dock_state`, `src/core/workspace_state.py:13`), splitter sizes,
  per-dock visibility map, active preset name.
- **Restore** (`apply_workspace_state()`, `:911-949`): `normalize_workspace()`
  (Qt-free tolerant validation in `src/core/workspace_state.py:28-57` — malformed
  payloads degrade to `{}`), `restoreState()`, splitter sizes, dock visibility,
  preset name + meter state reapplied. Returns `False` on empty payload.
- **Persistence paths**:
  1. *In-project*: embedded as `document.view["workspace"]` on save
     (`src/ui/main_window.py:2706`), reapplied on project open (`:2840-2841`).
  2. *In-session*: `save_workspace()` copies into `Session.ui_preferences["workspace"]`
     (`:973-978`). ⚠️ `Session.save_session()`/`load_session()` exist
     (`src/app/session.py:71,89`) but have **no callers in `src/`** — session-level
     workspace is currently in-memory only. (Pre-existing behavior; out of scope unless approved.)

### 1.8 Theme system today

- `src/ui/colors.py` — `PALETTE` dict, **32 tokens**, Premiere-like dark palette
  (`bg-dark #1f1f1f`, `bg-mid #232323`, `bg-light #2a2a2a`, `border-* #3a/#3d`,
  `text-primary #e6e6e6`, `text-secondary #9a9a9a`, `accent-blue/selected #2680eb`,
  `danger #e05a4e`, `track-video #2d4a68`, `track-audio #20503c`, status + meter tokens).
  `expand()` does literal `var(--token)` → hex replacement (QSS has no CSS vars).
- `src/ui/theme.qss` — 240 lines; every color is a palette token (one `rgba()` overlay
  exception). Covers QMainWindow, QToolBar, QDockWidget (+tabified titles),
  panel-container/headers, buttons (incl. `primary-action`/`#export_btn`),
  inputs, sliders (incl. monitor scrubber), lists, scrollbars, splitters,
  tabs, status bar, menus, tooltips, tool palette, timecode entry, track-header
  buttons, Lumetri sections, `fxToggle` checkboxes. Font stack:
  `"Segoe UI", "Roboto", "DejaVu Sans"` 12px; monospace timecode
  `"Courier New"/"Consolas"` 15px bold on `#101010`.
- **Painted (non-QSS) colors**: timeline `paint()` mostly uses `PALETTE[...]`
  (`timeline.py:262-541`) but keeps a few literals (`QColor(20,20,20,170)`,
  white-with-alpha brushes); `preview_engine.py:68,751` black fills;
  `audio_meter.py` is palette-driven. Media-bin thumbnails use `QIcon(pixmap)`.
- **Inline `setStyleSheet`**: 17 sites total — app sheet (1), `dialogs.py` danger
  labels (2), `media_bin.py` (11, all via `expand()`), `export_panel.py` (3).
  These bypass the central sheet and will not follow a QSS-only redesign.
- **Icons**: no action icons; only `app.ico`/`app_icon.png` and the two spin-arrow
  PNGs in `src/ui/assets/`. Toolbar/menus/panels are text-button driven today
  (transport glyphs like `|◀`, `{`, `}` are text).
- Prior art exists and is already implemented: `PREMIERE_PRO_UI_PLAN.md` (Phases 1–4)
  and `THEME_PLAN.md` (P1–P3 done, light theme deferred). A "premium" pass should
  build *on* this token system, not replace it. Regression coverage:
  `tests/test_ui/test_colors.py` (7 tests), `test_premiere_phase1_theme.py` (6),
  `test_premiere_layout.py` (6), `test_premiere_phase2_workspace.py` (16),
  `test_workspace_ui.py` (15) — 50 UI test files total in `tests/test_ui/`.

---

## 2. Proposed premium layout (for approval — NOT implemented)

Keep the proven skeleton; premium = refinement of chrome, hierarchy, spacing, states.
**No dock objectName, tab-group, signal, or preset changes.**

```
┌────────────────────────────────────────────────────────────────────────┐
│ MenuBar  File Edit View Workspace Help                                  │
├────────────────────────────────────────────────────────────────────────┤
│ Toolbar (grouped, icon+text later): Import │ Open Save │ Undo Redo │    │
│   Proxy │ FFmpeg │ Export            …  Editing|Color|Fx|Audio|Export  │
├──────────┬──────────────────────────────────────────────┬──────────────┤
│ Source   │  Program Monitor (VideoPlayerWidget)         │ Effect Ctrl  │
│ Monitor  │  transport · timecode · preview-mode         │ (tab: Color, │
│ (left top)│                                              │  Export)     │
├──────────┤──────────────────────────────────────────────┤  (right)     │
│ Project/ │  Timeline: control bar · tool palette │     │              │
│ Media Bin│  track headers + graphics view              │              │
│ (+Fx,    │  audio meter strip                          │              │
│  Captions)│                                             │              │
├──────────┴──────────────────────────────────────────────┴──────────────┤
│ StatusBar: dirty ● · timeline state · ffmpeg state · transient msgs    │
└────────────────────────────────────────────────────────────────────────┘
```

Changes vs today (visual only):

1. **Toolbar**: clearer grouping spacing, workspace switcher visually segmented
   (checkable group with pressed state), Export kept as the single primary action.
2. **Dock titles**: unify tab/active styling (accent underline only on the raised
   tab), consistent 11–12px semibold title, subtle close/float button states.
3. **Panel headers**: replace per-panel inline header styles with one
   `panel-title` treatment; section frames (`panel-container`) get a consistent
   1px border + 6px radius + inner padding rhythm.
4. **Program Monitor**: transport row becomes a single elevated bar (surface-2,
   radius), timecode readouts grouped right, scrubber track/thumb refined.
5. **Timeline**: control bar height/spacing normalized; tool-palette buttons get
   proper checked/hover states; track headers keep `track-header-video/audio` hues.
6. **Status bar**: keep permanent labels; add consistent padding and state colors
   (dirty amber, ffmpeg blue/green/red already tokenized).
7. Later (Phase 2+, separate approval): real icons for toolbar/transport,
   Source/Program monitor unification. Explicitly **not** Phase 1.

Everything user-visible that tests pin (objectNames such as `main_toolbar`,
`workspace-splitter`, `media_bin_dock`, `tool-select`, button texts, hidden
`file_status`/`_timecode_label`) stays identical.

## 3. Design system proposal

Extend, don't replace, the existing token pipeline (`colors.py` → `expand()` → `theme.qss`).

**Color tokens to add** (semantic layer on top of the current 32):

| Token group | Proposed tokens | Purpose |
|---|---|---|
| Surfaces | `surface-0/1/2/3` (map to current bg steps) | elevation ladder: window < panel < raised control < inset readout |
| Borders | `border-subtle`, `border-strong`, `border-focus` (= accent) | hairlines vs. emphasis vs. keyboard focus |
| Text | `text-tertiary` (between secondary/disabled) | captions, hints, muted labels |
| Accent states | `accent-hover`, `accent-pressed`, `selected-soft` (translucent blue for list rows) | hover/press/selection without hardcoding |
| Semantic | `success`, `warning` (aliases of status-ok/dirty kept for compat) | status/meter reuse |
| Controls | `input-bg`, `input-bg-focus`, `check-bg` | fields vs. panels |
| Track | keep `track-video/track-audio`; add `track-video-selected`, `track-audio-selected` | clip selection in `paint()` instead of `lighter()` math + literals |

Existing token names/values are **kept** (tests and `paint()` code depend on them);
new tokens are additive. Literal `QColor(20,20,20,170)` / white-alpha brushes in
`timeline.py` paint and black fills in `preview_engine.py` become tokens
(e.g. `clip-overlay`, `preview-black`) in Phase 1 only if trivially safe.

**Shape/spacing/typography** (QSS literals — QSS has no variables, so these live in the sheet):

- Radius scale: 3px (current) → 4px controls, 6px panel containers, 8px monitor frame.
- Spacing rhythm: 4 / 8 / 12 px padding steps in toolbars, dock titles, panel frames.
- Type scale: 11px micro-labels (hints/status), 12px body (unchanged), 13px semibold
  section titles, 15px timecode (unchanged). Font stack unchanged (`Segoe UI` first).

**Component states to define once in QSS**: `:hover`, `:pressed`, `:checked`,
`:disabled`, `:focus` for buttons/tool-buttons/tab-bar/dock-title buttons; selected
list rows (`selected-soft` fill + accent left border where supported).

**Consciously deferred**: light theme (already deferred in `THEME_PLAN.md` P4),
icon set, animations/transitions (Qt QSS has none worth the risk), custom window frame.

## 4. Required file changes (Phase 1 proposal — none made yet)

| File | Change | Risk gate |
|---|---|---|
| `src/ui/colors.py` | Add semantic tokens (§3); `expand()` unchanged | `test_colors.py` must pass; no existing token renamed/revalued |
| `src/ui/theme.qss` | Premium pass: surfaces, radii, toolbar/dock/tab/menu/status/slider/scrollbar polish, focus states | Visual-only; keep every existing selector (objectName-based selectors are load-bearing) |
| `src/ui/main_window.py` | Chrome only: toolbar grouping/spacing, workspace-switcher segmented look via objectName property, dock factory title/tooltip cosmetics. **No** signal, preset, objectName, or layout-structure changes | `test_premiere_layout.py`, `test_premiere_phase2_workspace.py`, `test_workspace_ui.py` |
| `src/ui/panels/media_bin.py`, `src/ui/panels/export_panel.py` | Remove inline `setStyleSheet(expand(...))` header/frame styles → rely on `panel-title`/`panel-container` QSS (only where identical rendering is verified) | Screenshot/`test_f2_panels.py`, export/media-bin tests |
| `src/ui/panels/timeline.py`, `src/ui/widgets/audio_meter.py`, `src/ui/preview_engine.py` | Optional Phase 1b: replace 3–4 literal `QColor` fills with palette tokens in `paint()` paths | `test_m9_1_wave4_paint_smoke.py` |
| `tests/test_ui/test_colors.py` (+ maybe phase-1 theme test) | Assert new tokens exist/expand; assert no literal hex in `theme.qss` beyond the existing `rgba()` overlay | — |
| `docs/PREMIUM_UI_DISCOVERY_REPORT.md` | This report; Phase 1 completion note appended later | — |

Explicitly **not** in Phase 1: `src/core/*`, project/session persistence formats,
`BasePanel` contract, panel class APIs, new widgets, icons/packaging changes.

## 5. Risk assessment

| # | Risk | Severity | Mitigation |
|---|---|---|---|
| R1 | Renaming a dock/objectName breaks `saveState()`/`restoreState()` and saved project workspaces (§1.7) | **High** | Freeze all dock objectNames + tab groups; verify with phase-2 workspace tests + manual save/restore round-trip |
| R2 | Deleting hidden `file_status`/`_timecode_label` breaks `setText` callers (§1.3) | Medium | Keep both labels, hidden, exactly as today |
| R3 | QSS selector specificity regressions (objectName vs type selectors; `:checked` on workspace actions) | Medium | Additive rules only; no selector removal; screenshot diff per panel |
| R4 | Inline `setStyleSheet` in media_bin/export panels silently overrides new QSS → half-premium look | Medium | Migrate those 14 sites to QSS classes in Phase 1 (§4) or explicitly accept |
| R5 | Tests pinning texts/objectNames/layout (50 UI test files) fail on cosmetic refactors | Medium | Treat tests as the contract; run `tests/test_ui` fully before/after; update tests only where a token/style assertion legitimately changes |
| R6 | `paint()` color changes alter clip/track rendering subtly (timeline thumbnails, meters) | Low–Med | Phase 1b isolation for literal→token swaps; paint-smoke tests |
| R7 | Contrast/accessibility drift (e.g. new `text-tertiary` too dim on `bg-mid`) | Low | Keep tertiary ≥ `#7a7a7a` on `#232323`; verify dirty/ffmpeg status colors unchanged |
| R8 | Spin-arrow PNG absolute-path substitution in `src/main.py` breaks if QSS image refs change | Low | Don't touch `__SPIN_UP__/__SPIN_DOWN__` placeholders or asset names |
| R9 | Scope creep into Phase 2 (icons, monitor unification, light theme) destabilizes a working M9.1 build | **High** (process) | Hard phase gate: Phase 1 = tokens + QSS + chrome only; everything else needs separate approval |
| R10 | Accidental branch/tag damage | Low | Work stays uncommitted until approval; `m9-rc1-safe` and `main` untouched in Phase 0 (verified §0) |

Overall: **low technical risk if Phase 1 stays visual-only**; the dangerous axes are
layout-structure/persistence (R1) and scope (R9), both avoided by the plan in §6.

## 6. Phase 1 implementation plan (proposed — awaiting approval)

**Branching/commit policy (proposal):** create a feature branch (e.g. `premium-ui`)
off `main` *only after approval*; one commit per step below; no push/merge without
explicit go-ahead. `main`, `m9-rc1-safe`, and `origin/windows-work` remain untouched.

1. **Tokens** — add semantic tokens to `src/ui/colors.py` (§3), values chosen to render
   current surfaces identically where a 1:1 map exists. Extend `test_colors.py`.
   Gate: `test_colors.py` green, app launches, screenshot ≈ today.
2. **QSS premium pass** — `src/ui/theme.qss` only: surfaces/elevation, radius scale,
   toolbar + workspace-switcher segmentation, dock titles/tabs, menus, status bar,
   sliders/scrollbars, focus/pressed/disabled states. No selector deletions.
   Gate: `test_premiere_phase1_theme.py` + visual check of every panel.
3. **Chrome wiring** — `main_window.py` cosmetics only (toolbar spacing/group
   separators, dock factory tooltips); migrate media_bin/export inline styles to QSS.
   Gate: `test_premiere_layout.py`, `test_premiere_phase2_workspace.py`,
   `test_workspace_ui.py`, `test_f2_panels.py` green.
4. **Paint literals (optional 1b)** — swap the few literal `QColor`s in
   `timeline.py`paint/`preview_engine.py` for palette tokens.
   Gate: `test_m9_1_wave4_paint_smoke.py` + timeline screenshot.
5. **Verification** — full `tests/test_ui` run; manual checks: launch, switch all 5
   workspaces, save/restore workspace, open a saved project (workspace restore),
   play/scrub/trim, export panel render. Screenshot set: main window, timeline,
   each dock tab, dialogs.
6. **Report back** — summary diff (files, screenshots, test counts) and stop for
   approval before Phase 2 (icons, monitor polish, any structural work).

**Acceptance criteria for Phase 1:** zero behavior/signal/persistence changes;
all existing UI tests pass (or only token-assertion tests updated, noted explicitly);
saved workspaces from the current build still restore; premium look achieved purely
via tokens + QSS + minor chrome.

---

*End of Phase 0. Stopping here for approval — no `src/` changes made.*

---

# Phase 1 Summary — Premium UI (branch `premium-ui`, uncommitted)

**Status:** Implemented on branch `premium-ui` only. No commit, no push.
`main` still at `9bf769d24c3692149a9a19f044c6bc92db43a8b5`; tag `m9-rc1-safe`
still at `e967bc13388ed75ce20fee335c3abda7d976be03`; `HEAD` unchanged
(`9bf769d…`); `origin/windows-work` not merged.

## What changed (8 files, +213/−95)

1. **`src/ui/colors.py`** — additive semantic token block; legacy tokens frozen.
   Surfaces `surface-0…4` (aliases of bg-dark/mid/light), `border-subtle`,
   `border-strong`, `border-focus`, `toolbar-bg`, `dock-title-bg`,
   `text-tertiary`, `accent-hover`, `accent-pressed`, `selected-soft`
   (== legacy `checked-bg`), `input-bg`, `input-bg-focus`, `success`,
   `warning`, `track-video/audio-selected`, `preview-black`, plus paint-only
   `clip-hidden-overlay` (`#AA141414` == `QColor(20,20,20,170)`) and
   `transition-wash` (`#2DFFFFFF` == `QColor(255,255,255,45)`; 8-digit hex is
   `#AARRGGBB` in Qt — verified).
2. **`src/ui/theme.qss`** — premium pass on existing selectors (toolbar/dock/
   buttons/inputs/tabs/menus/status/scrollbars, `:pressed`/`:focus` states,
   radius/spacing) + migrated selectors `media-bin-toolbar`, `media-bin-bins`
   (incl. `:checked` and `[dropHover="true"]`), `media-bin-details-title`,
   `media-bin-detail-thumb`, `encoder-status-label`, `muted-label-tertiary`,
   `panel-container-raised`, `QListWidget#media_bin_list`. No literal hex.
3. **`src/ui/panels/media_bin.py`** — ALL inline `setStyleSheet` removed
   (incl. `_TOGGLE_CHECKED_CSS`); replaced by objectNames above; `expand`
   import dropped (`PALETTE` kept). Visual values preserved via QSS aliases.
4. **`src/ui/panels/export_panel.py`** — ALL inline `setStyleSheet` removed;
   settings/progress frames → `panel-container-raised`; `expand` import dropped.
5. **`src/ui/panels/timeline.py`** — paint literals → `PALETTE` tokens
   (hidden-track wash, 2× transition wash). No geometry/logic change.
6. **`src/ui/preview_engine.py`** — program-monitor fill → `preview-black`
   token (pure-black video frame fill untouched).
7. **`src/ui/main_window.py`** — chrome-only: `toolbar.setToolButtonStyle(
   Qt.ToolButtonTextOnly)` and central splitter `setHandleWidth(5)` (matches
   QSS). Dock objectNames, tab groups, workspace presets, signals, hidden
   `file_status`/`_timecode_label` untouched.
8. **`tests/test_ui/test_colors.py`** — new premium token/QSS/migration tests.

## Verification

- `test_colors.py` + `test_premiere_phase1_theme.py`: **15 passed** (1 initial
  failure fixed: legacy test requires `var(--checked-bg)` in QSS; value is
  identical to `selected-soft`, restored in `QToolButton:checked` — no visual
  change).
- Batch (premiere layout/phase2-workspace, workspace UI, media-bin
  project/thumbnail/drag/persistence, export panel/cancel, f2 panels, polish
  gaps2, transitions, paint smoke): **134 passed** in the same run.
- `test_premiere_phase3/4/gaps`: **37 passed**.
- Manual offscreen smoke: expanded QSS has no unexpanded `var(--` tokens;
  `MainWindow` → `workspace_state()` → `apply_workspace_preset('color')` →
  `apply_workspace_state(saved)` round-trips exactly (`s0 == s2`).
- `grep`: zero `setStyleSheet`/`styleSheet=` remain in `media_bin.py` and
  `export_panel.py`; imports compile clean.

## Deliberately NOT done (Phase 2+)

No layout restructuring, no icons, no dock/objectName changes, no signal or
persistence changes, no `dialogs.py` migration. Stopping here for approval —
no commit/push, no Phase 2 started.

---

# Phase 2 Summary — Premium UI (branch `premium-ui`, uncommitted)

**Status:** Implemented on `premium-ui` from Phase 1 commit `1157d09…`.
**Not committed, not pushed** — awaiting review/approval. `main`
(`9bf769d…`) and tag `m9-rc1-safe` (`e967bc1…`) untouched;
`origin/windows-work` not merged. (Phase 1 above is committed/pushed as
`1157d09`; this section describes the *uncommitted* Phase 2 work only.)

## What changed (7 files: 1 new, 6 modified)

1. **`src/ui/icons.py` (NEW)** — code-drawn flat icons via `QPainter`
   (no binary assets to license/bundle): 18px logical rendered at 2×,
   `PALETTE[text-primary]` normal / `PALETTE[disabled-fg]` disabled,
   cached `dict`, `app_icon(name)` raises `KeyError` on unknown names.
   16 glyphs: play, pause, stop, prev/next-frame, goto-start/end,
   fullscreen, import, export, open, save, undo, redo, proxy, configure.
2. **`src/ui/main_window.py`** — `setIcon` on undo/redo/open/save/save-as/
   generate-proxy/use-proxies/configure actions; `tool()` helper gained
   `icon_name` (Import/Export buttons); toolbar switched Phase 1
   `ToolButtonTextOnly` → `ToolButtonTextBesideIcon`. Workspace switcher
   actions deliberately icon-free (segmented text chrome). All texts,
   objectNames, tab groups, presets, signals unchanged.
3. **`src/ui/player.py`** (Program Monitor) — play/pause/stop/fullscreen
   icons; `_handle_state_changed` swaps icons together with the dynamic
   Play/Pause texts. Glyph-only buttons unchanged.
4. **`src/ui/panels/monitor.py`** (Source Monitor) — prev-frame/play/
   pause/stop/next-frame icons; `_on_player_state` swaps play/pause icons
   with their dynamic texts. Mark in/out glyph buttons unchanged.
5. **`src/ui/dialogs.py`** — last inline `setStyleSheet` sites migrated:
   missing-file danger state is now the `dangerText` dynamic property
   (+ unpolish/polish) styled by QSS. Zero `setStyleSheet` remains in
   `dialogs.py` (and none in media_bin/export from Phase 1).
6. **`src/ui/theme.qss`** — appended Phase 2 block: `QWidget#video_widget,
   QWidget#preview_frame` on `preview-black` (square corners deliberate —
   a radius would be covered by the video surface) and
   `QLabel[dangerText="true"]` danger/bold rule.
7. **`tests/test_ui/test_colors.py`** — new
   `test_premium_phase2_icons_and_dialog_migration`: all 16 icons
   non-null with >20 painted px, cache identity, toolbar/icon wiring
   source checks, QSS rules present, dialog danger property functional
   (incl. `styleSheet() == ""`).

No layout restructuring, no dock/objectName/signal/persistence changes,
no text changes anywhere (icons sit beside existing labels), no binary
assets, no light theme/animations (still deferred).

## Verification

- `test_colors.py` + `test_premiere_phase1_theme.py` +
  `test_clip_properties_dialog.py`: **18 passed**. (First run crashed the
  process — the new test created a `QGuiApplication` then built a
  `QDialog`; fixed to `QApplication` in the test. No src defect.)
- Broader batch (premiere layout/phase2-workspace/phase3/phase4/gaps,
  workspace UI, media-bin project/thumbnail/drag/persistence, export
  panel/cancel, f2 panels, polish gaps2, transitions W2, paint smoke,
  phase6 bugfixes, wiring): **177 passed**, 1 pre-existing
  DeprecationWarning (QMouseEvent ctor in a test).
- Manual offscreen smoke: QSS expands with no leftover `var(--`;
  toolbar style is `ToolButtonTextBesideIcon`; Import/Open/Save/Undo/
  Redo/Export actions have non-null icons with unchanged texts;
  workspace actions icon-null by design; player play/pause icons swap
  correctly on Playing/Paused; workspace save/restore round-trips
  exactly (`s0 == s2`).
- `git status`: only the 7 Phase 2 files above (6 modified + new
  `src/ui/icons.py`); `HEAD` still `1157d09…`.

Stopping here for approval — no commit/push, no Phase 3 started.

---

# Phase 3 Summary — Premium UI (branch `premium-ui`, uncommitted)

**Status:** Implemented on `premium-ui` from Phase 2 commit `e149be9…`.
**Not committed, not pushed** — awaiting review/approval. `main`
(`9bf769d…`) and tag `m9-rc1-safe` (`e967bc1…`) untouched;
`origin/windows-work` not merged. (Phases 1–2 above are committed/pushed
as `1157d09`/`e149be9`; this section describes *uncommitted* Phase 3.)

Scope was fixed at planning time: **chrome-only monitor unification +
§2 remainder** — additive container names/properties and QSS rules.
Explicitly excluded and not done: monitor class/signal merge, light
theme, animations, custom frame, any renaming/removal of existing
objectNames or texts.

## What changed (4 files, +67/−1)

1. **`src/ui/player.py`** (Program Monitor) — the existing top transport
   row is wrapped in a new `QFrame#monitor-transport-bar` container
   (additive only; same widgets, order, stretch, texts, objectNames).
2. **`src/ui/panels/monitor.py`** (Source Monitor) — existing controls
   frame keeps `panel-container` and gains the additive
   `transportBar=True` property, marking it as the same unified
   transport bar. Both monitors' classes/signals untouched.
3. **`src/ui/theme.qss`** — appended Phase 3 block: shared elevated
   transport-bar surface (`surface-2`, `border-mid`, radius 6) for
   `QFrame#monitor-transport-bar` and `QFrame[transportBar="true"]`;
   scrubber parity (`monitor-scrubber` + `timeline_slider` shared
   `:hover`/`:pressed` handle states); timeline control-bar bottom
   border strengthened to `border-mid`; tool-palette
   (`#tool-select`/`#tool-razor`) `:pressed`/`:focus` states.
   Status bar (§2.6) was checked against existing Phase 1 rules
   (surface, padding, tokenized dirty/ffmpeg state colors) — already
   compliant, deliberately unchanged.
4. **`tests/test_ui/test_colors.py`** — new
   `test_premium_phase3_monitor_unification`: container/property wiring
   in both monitors, all pre-existing objectNames still present, QSS
   rules present, expanded sheet free of `var(--`.

## Verification

- Targeted batch (`test_colors`, premiere phase1 theme/phase3/layout/
  phase2-workspace, phase6 bugfixes, wiring, paint smoke):
  **79 passed**.
- Remaining broader batch (workspace UI, media-bin ×4, export ×2, f2
  panels, polish gaps2, transitions W2, premiere phase4/gaps,
  clip-properties dialog): **117 passed** (1 pre-existing QMouseEvent
  DeprecationWarning in a test). Total Phase 3 runs: **196 passed**.
- Manual offscreen smoke: expanded QSS has no leftover `var(--`;
  `QFrame#monitor-transport-bar` found in Program Monitor with
  `play_btn` inside it; exactly one `transportBar=True` frame in Source
  Monitor; scrubber objectNames intact; player play/pause icon+text
  swaps verified on Playing/Paused; workspace save/restore round-trips
  exactly (`s0 == s2`) after applying the `color` preset.
- `git status`: only the 4 Phase 3 files above; `HEAD` still `e149be9…`.

**Remaining deferred (unchanged):** light theme (`THEME_PLAN.md` P4 —
needs second palette + `expand()` parameterization + session wiring +
`paint()` handling; proposed as its own phase), full monitor
class merge, animations, custom window frame.

Stopping here for approval — no commit/push, no Phase 4 started.

---

# Phase 4 Summary — Light Theme + Live Switcher (branch `premium-ui`, uncommitted)

**Status:** Implemented on branch `premium-ui` from `dfcd94f…`. No commit,
no push. `main` (`9bf769d…`), tag `m9-rc1-safe` (`e967bc1…`) and
`origin/windows-work` untouched.

## What changed (13 modified + 2 new incl. this report)

1. **`src/ui/colors.py`** — `LIGHT_PALETTE` with the complete dark key set,
   `THEMES = {"dark": PALETTE, "light": LIGHT_PALETTE}`, `DEFAULT_THEME`,
   active-theme state with `theme_names()` / `active_theme()` /
   `active_palette()` / `set_active_theme()` (raises on unknown), and
   `expand(text, palette=None)` which still defaults to dark. Three new
   tokens (`overlay-bg`, `overlay-fg`, `menu-selected-fg`) whose dark values
   are the former literals, so the dark sheet renders identically.
2. **`src/ui/theme.qss`** — monitor overlay now uses
   `var(--overlay-fg)` / `var(--overlay-bg)` (no rgba literal); menu bar and
   menu selected items use `var(--menu-selected-fg)` so selection text stays
   readable in both themes.
3. **`src/ui/theme.py`** (new) — `theme_qss_path()`, `load_theme_sheet(theme)`
   (expands against that theme's palette and wires the spin-arrow PNGs),
   `apply_theme(app, theme)` (sets the active theme, stylesheet, and re-themes
   icons; `False` when unavailable).
4. **`src/app/preferences.py`** (new) — JSON preferences under
   `user_data_dir()/ui_preferences.json`; tolerant `load_preferences`,
   `save_preferences`, `load_theme()` (validates, falls back to dark) and
   `save_theme()`.
5. **`src/main.py`** — startup now `apply_theme(app, load_theme())`; the
   expansion/spin substitution block moved into `theme.py`.
6. **`src/ui/main_window.py`** — View ▸ Theme submenu with an exclusive
   `QActionGroup` (`theme-dark` / `theme-light` objectNames), `set_theme()`
   applies live, updates the session preference and persists it.
7. **`src/ui/icons.py`** — cache keyed by `(name, active_theme())`, colors read
   `active_palette()`, new `set_theme_icon()` tags targets with a
   `themeIconName` property, and `reapply_theme_icons()` redraws them after a
   switch.
8. **Paint paths** — `timeline.py`, `preview_engine.py`, `audio_meter.py`,
   `media_bin.py` now resolve `active_palette()` per paint; `player.py` and
   `monitor.py` use `set_theme_icon()` so play/pause swaps stay tagged.
9. **`tests/test_ui/test_colors.py`** — new Phase 4 tests (light palette key
   completeness, explicit-palette expansion, active-theme switch/restore,
   preferences round-trip incl. corrupt file, switcher wiring). Two legacy
   source-location assertions were moved with the code: the spin-arrow check
   now reads `theme.py`, and the timeline check now looks for
   `active_palette` instead of `PALETTE` (same intent: no inline hex).

## Verification

- `test_colors` + `test_premiere_phase1_theme` + `test_clip_properties_dialog`:
  **24 passed**.
- Broader batch (premiere layout/phase2-workspace/phase3/phase4/gaps, workspace
  UI, media-bin ×4, export ×2, f2 panels, polish gaps2, transitions W2, paint
  smoke, phase6 bugfixes, wiring): **177 passed**, 1 pre-existing QMouseEvent
  deprecation warning.
- Offscreen smoke (`QT_QPA_PLATFORM=offscreen`): dark applies by default with
  no leftover tokens; `MainWindow` starts with Dark checked; switching to
  Light updates the stylesheet, redraws icons into the light cache, writes
  `"light"` to the preferences file, and leaves workspace save/restore
  round-tripping exactly; switching back restores dark and persists it;
  every token expands in both palettes.

## Deliberately NOT done

No dock/objectName/signal/workspace changes, no monitor class merge, no
animations, no custom frame, no commit/push. Stopping here for approval.

---

# Layout Clipping Fixes (branch `premium-ui` from `0d67916…`, uncommitted)

**Status:** Implemented and verified; no commit/push yet (waiting for
go-ahead). `main`, tag `m9-rc1-safe` and `origin/windows-work` untouched.

## Root causes (measured offscreen at the default workspace size)

1. **Program Monitor transport** — the single QHBoxLayout needed ≥1032px of
   minimum width while the default workspace gives the monitor **304px**, so
   the timecode readout and Fullscreen button were cut at the right edge.
2. **Effect Controls ▸ Speed / Duration** — the 47-character
   `Smooth Slow-Mo (Optical Flow / minterpolate)` QCheckBox needed ~554px and
   forced the whole speed group (and the panel) wider than the dock, cutting
   the `1.00x` spin arrows and the last preset button.
3. **Timeline control bar** — 40px bar with 9px margins held 24px buttons
   (2px vertical overflow); long rows pushed the marker/zoom controls into
   the scroll area.

## Changes (5 files)

- **`src/ui/player.py`** — transport split into three compact stacked rows
  inside the same `monitor-transport-bar` frame (transport buttons; timecode
  + entry; preview combo + Fullscreen). Same widgets, texts, objectNames and
  signal wiring. Timecode entry 112→84px, preview combo 72px, row
  margins/spacing 3/2px.
- **`src/ui/panels/workspace.py`** — speed body gets objectName
  `speed-body` (QSS hook); preset row spacing 3; the slow-mo checkbox keeps
  its tested text but uses `QSizePolicy.Ignored` horizontally so its width no
  longer forces the panel; full explanation retained in the tooltip.
- **`src/ui/panels/timeline.py`** — control bar 40→34px with 4/2px margins and
  4px spacing (24px buttons now fit); ruler tick labels are clamped to the
  visible band (`max(x + 3, rect.left() + 3)`) so the leftmost label is never
  cut off when scrolled.
- **`src/ui/theme.qss`** — compact descendant rules for the transport bar
  (11px buttons, 30px min width, tighter timecode/entry/combo), speed body
  (10px preset buttons, spin min width), and timeline control bar
  (11px buttons/labels, tighter spin buttons). No legacy selector removed.
- **`docs/PREMIUM_UI_DISCOVERY_REPORT.md`** — this section.

## Verification

- Transport rows at 304px bar: minimum widths 284 / 227 / 113 ≤ 298 available;
  every child stays inside the bar (both themes).
- Speed panel minimum width 519 → **226px**, fitting the 232px dock; spin and
  presets stay inside the body.
- Timeline control bar keeps every widget inside itself (`bar == sizeHint`);
  the existing horizontal scroll area covers narrow windows.
- Tests: 119 passed (speed, workspace, wiring, paint smoke, colors, theme,
  premiere phase 1/3/4, layout, polish gaps2, timeline mouse) + 122 passed
  (repeat incl. phase6) + 94 passed (premiere phase2 workspace, media bin ×4,
  export ×2, f2 panels, transitions, premiere gaps, clip properties dialog).
  Two intermediate issues were my own/transient: one flaky source-monitor
  playback test passed on rerun, and an initial checkbox text change was
  reverted because `test_clip_speed_w1` pins the original text.
- No dock objectNames, tab groups, workspace presets, signals or tests were
  changed.

## Follow-up: Speed / Duration narrow-dock fit (Phase 5)

**Root cause:** the Effect Controls scroll content is forced to 545 px by
other effect groups, while the dock viewport is ~205 px. The Speed /
Duration body therefore stretched to ~519 px: the 4 presets laid out in one
row (1.0x/2.0x landed off-screen), the checkbox text (484 px) ran past the
right edge, and the speed spinbox arrows sat at the far right.

**Fix (only `src/ui/panels/workspace.py`):**
- The speed body now tracks the scroll viewport (`eventFilter` on the
  viewport resize) and caps its width to the visible area, so every speed
  control stays inside the dock.
- Preset buttons moved from one `QHBoxLayout` row to a 2x2 `QGridLayout`
  (all four presets visible at narrow width).
- New `_WrappingCheckBox` paints the pinned full label
  "Smooth Slow-Mo (Optical Flow / minterpolate)" wrapped over multiple
  lines (text/tooltip unchanged, `heightForWidth` + resize reservation).
- The "Timeline duration: …" readout wraps instead of clipping.

**Verification:** real dock viewport 205 px → speed body 189 px; preset
right edges 92/188, spin right edge 188, checkbox 189x56 painted in both
themes. 97 tests passed (clip speed W1, workspace UI, colors, wiring,
premiere layout, polish gaps2, paint smoke, premiere phase2 workspace, f2
panels). No QSS, objectName, signal, workspace or test changes.

---

## Follow-up: Effect Controls scroll width + Program timecode pair (Phase 6)

**Symptoms (from the live screenshot):** the lower Effect Controls sections
(Color Grade / Tint row, Reset Speed) clipped against the dock edge / right
scrollbar, and the editable timecode in the Program Monitor transport was cut
off on its left edge.

**Root causes (measured offscreen at the default workspace):**
- The Effect Controls scroll content was forced to **528 px** by the widest
  effect groups while the dock viewport was **198 px**. A horizontal
  scrollbar appeared and the lower rows sat outside the visible area; the
  Phase 5 cap only constrained the Speed body.
- `QLineEdit#timecode-entry` was fixed at **84 px** while its rendered text
  needed **132 px**. `setText()` parks the cursor at the end, so the entry
  scrolled and hid the beginning of the timecode.

**Fix (2 files, layout-only):**
- `src/ui/panels/workspace.py` — the viewport resize filter now caps the
  scroll *content* (`scroll.widget()`) to the viewport width as well, so no
  horizontal scrollbar is created and every group lays out inside the dock;
  the existing Speed body cap stays.
- `src/ui/player.py` — `_fit_timecode_entry()` sizes the entry from its own
  font metrics (`advance("00:00:00:00") + 22`), re-run from `showEvent` so it
  follows the applied stylesheet/DPI; the programmatic sync also resets the
  cursor to position 0 so the start is shown when it is not focused.

**Verification:** dark theme viewport 198 → content 198, horizontal scrollbar
gone, Tint readout right edge 185, Reset Speed right edge 173; timecode entry
154 px vs 132 px text (not clipped). Light theme: viewport 205 → content 205,
Tint readout 191, entry 143 px vs 121 px text, cursor 0. 115 tests passed
(clip speed W1, workspace UI, colors, wiring, premiere phase3/layout,
polish gaps2, paint smoke, premiere phase2 workspace, f2 panels). No
objectName, signal, workspace, QSS or test changes.
