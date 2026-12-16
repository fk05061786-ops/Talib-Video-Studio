# Talib Video Studio — Complete Project Discovery & Development Audit

**Audit date:** 2026-11-27
**Scope:** read-only inspection of the current working tree; no Phase 3C implementation performed.
**Post-audit note (2026-12-05):** Windows install/runtime fixes and the updated
test result (515 tests, 0 failures, 20 skipped) are documented in
`docs/WINDOWS_FIXES.md`. Some statements below describe the pre-fix tree.
**Environment:** Linux (Termux PRoot), aarch64, Python 3.12.3 and 3.14.10, no PySide6 installed, FFmpeg 6.1.1 available only via a temporary external wrapper path (`/tmp/opencode/ffbin`), no `/dev/dri` GPU device.
**Working tree:** Phase 3A/3B work is present as uncommitted modifications/untracked files; last two commits are `538e484` (v1–v5 + Windows build setup) and `211803a` (Phase 2A–2F).

---

## 1. Project overview

Talib Video Studio is a Python/PySide6 desktop non-linear video editor aimed at Windows. It uses Qt for the docking GUI, QGraphicsView for the timeline, Qt Multimedia for preview playback, and the FFmpeg CLI for all decoding of media assets and for rendering exports. The current tree contains a Qt-free core (edit geometry, serialization, FFmpeg command building), a PySide6 UI layer, a PyInstaller spec, and a `unittest` suite.

The application entry point is `src/main.py:92` (`main()`), which loads `.env.hub`, resolves FFmpeg/ffprobe through `src/utils/ffmpeg_manager.py:101`, loads `src/ui/theme.qss`, and constructs `MainWindow` from `src/ui/main_window.py:98`.

---

## 2. Complete folder structure

```
Talib-Video-Studio/
├── .env.hub                      # runtime env defaults (no FFmpeg paths currently set)
├── requirements.txt              # PySide6>=6.6, pyinstaller>=6.0
├── talib_video_studio.spec       # PyInstaller Windows build spec
├── environment_analysis.md       # capability/architecture notes (not a phase report)
├── HUB_CONTEXT.md -> shared-tools/HUB_CONTEXT.md
├── opencode.json -> freellmapi/opencode.json
├── docs/
│   ├── deployment.md             # Windows build + GUI smoke-test instructions
│   └── superpowers/plans/
│       └── 2026-11-23-talib-video-studio-light.md   # outdated MVP plan
├── assets/                       # empty
├── config/                       # empty
├── examples/                     # empty
├── scripts/
│   └── build_exe.py              # PyInstaller build wrapper
├── src/
│   ├── main.py                   # entry point
│   ├── app/
│   │   ├── project.py            # Project, MediaClip, Sequence
│   │   ├── session.py            # Session/WindowState/PanelState (not fully wired)
│   │   ├── startup.py            # effect registry initialization
│   │   └── __init__.py
│   ├── core/                     # Qt-free algorithms + FFmpeg helpers
│   │   ├── audio.py              # PCM -> waveform peaks
│   │   ├── audio_mixer.py        # gain/fades/loudnorm filters
│   │   ├── builtin_effects.py, effects_registry.py
│   │   ├── chroma.py, grading.py, text_styles.py, subtitles.py, markers.py, keyframes.py
│   │   ├── export.py, export_validation.py, export_helpers.py, render_presets.py
│   │   ├── media.py              # ffprobe info/frame extract/QPixmap thumbnails
│   │   ├── media_cache.py        # PHASE 3B: cached thumbnails/waveforms
│   │   ├── project_file.py       # .tvs JSON serialization
│   │   ├── proxy.py, timecode.py, viewport.py, integration.py
│   │   ├── sequence_renderer.py  # PHASE 3A: timeline -> single MP4
│   │   ├── shortcuts.py, timeline.py, timeline_ops.py, transitions.py, undo.py
│   │   └── __init__.py
│   ├── plugins/effects/, plugins/exporters/   # empty extension folders
│   ├── ui/
│   │   ├── dialogs.py            # import/export/FFmpeg settings dialogs
│   │   ├── main_window.py        # toolbar + docks + export orchestration
│   │   ├── player.py             # Program Monitor (QMediaPlayer)
│   │   ├── theme.qss             # dark Qt stylesheet
│   │   ├── panels/
│   │   │   ├── base_panel.py, export_panel.py, media_bin.py, monitor.py
│   │   │   ├── timeline.py        # PHASE 3B: zoom/seek/multi-select/assets
│   │   │   └── workspace.py       # Effects/Properties/Color panels
│   │   └── __init__.py
│   └── utils/
│       ├── ffmpeg.py             # FFmpegExporter + QThread workers
│       ├── ffmpeg_manager.py     # PATH/config/bundle detection + -version probe
│       ├── packaging.py          # binary resolution + PyInstaller helpers
│       └── __init__.py
└── tests/
    ├── test_core/                # 26 headless test modules
    ├── test_ui/test_wiring.py    # static + optional dynamic Qt tests
    └── test_plugins/             # empty
```

No `README`, `CHANGELOG`, `TODO`, or phase-report markdown files exist. Phase status below is derived from source, tests, git history, and the supplied task descriptions.

---

## 3. Architecture overview

* **Entry/bootstrap:** `src/main.py` loads `.env.hub`, builds `FFmpegManager`, verifies binaries with `-version`, sets `FFMPEG_PATH`/`FFPROBE_PATH`, loads the QSS, creates `MainWindow`, installs an exception hook that writes `talib_video_studio_error.log`.
* **Core (Qt-free by convention):** `src/core/timeline_ops.py`, `undo.py`, `transitions.py`, `project_file.py`, `text_styles.py`, `grading.py`, `chroma.py`, `sequence_renderer.py`, `media_cache.py` contain pure logic testable without a display. Exception: `src/core/media.py:15` imports `PySide6.QtGui`, so that module is not headless.
* **Timeline model:** `TimelinePanel` stores dict-based clips (`id`, `path`, `start`, `duration`, `track_index`, `in_point_ms`, `out_point_ms`, `speed`, effects) and snapshots them into `TimelineState` (`src/core/undo.py:23`). `TimelineState` now also carries `hidden_tracks` and project `view` (zoom/scroll) is stored on `ProjectDocument` (`src/core/project_file.py:43`).
* **Export pipeline:** two paths — legacy single-source `FFmpegExporter.export_video()` (`src/utils/ffmpeg.py:315`) and timeline sequence renderer `SequenceRenderer.render()` (`src/core/sequence_renderer.py:438`). `MainWindow.handle_export()` (`src/ui/main_window.py:982`) and `ExportPanel._start_export()` choose the sequence path whenever timeline clips exist.
* **Threading:** `ExportWorkerThread` (`src/utils/ffmpeg.py:480`) and `SequenceRenderWorker` (`src/utils/ffmpeg.py:591`) run subprocesses off the GUI thread, emit `progress/status/finished_export`, and support cooperative cancellation.
* **Preview:** `VideoPlayerWidget` (`src/ui/player.py:45`) is the Program Monitor; `MonitorPanel` (`src/ui/panels/monitor.py:45`) hosts Source and Program `QMediaPlayer`/`QAudioOutput`/`QVideoWidget` instances. Timeline playhead changes are connected to both (`src/ui/main_window.py:353-357`).

---

## 4. Dependencies

| Dependency | Declared | Present here | Purpose |
|---|---|---|---|
| PySide6 | `requirements.txt`: `PySide6>=6.6` | NOT INSTALLED (both Python 3.12 and 3.14) | GUI, Qt Multimedia, QThread, QGraphicsView |
| PyInstaller | `requirements.txt`: `pyinstaller>=6.0` | NOT VERIFIED | Windows EXE build via `talib_video_studio.spec` |
| FFmpeg/ffprobe | external binaries | 6.1.1 via temporary `/tmp/opencode/ffbin` wrappers only; NOT on default PATH | export, thumbnails, waveforms, probing |
| Qt Multimedia backend | implicit | NOT VERIFIED (no Qt installed) | decoded video/audio playback |
| Standard library | `json`, `subprocess`, `dataclasses`, `pathlib`, `hashlib`, `shutil`, `unittest` | yes | core logic |

No third-party media/ML/numpy/OpenCV dependency is used. `src/plugins/effects` and `src/plugins/exporters` are empty.

---

## 5. Phase-by-phase implementation status

| Phase | Status | Evidence |
|---|---|---|
| MVP / v1–v5 | **Implemented / historically committed** | `git log` commit `538e484`; `docs/deployment.md` documents Windows build flow. |
| Phase 2A–2F (NLE core) | **Implemented + headless-tested** | commit `211803a`; modules `timeline_ops.py`, `undo.py`, `transitions.py`, `keyframes.py`, `markers.py`, `subtitles.py`, `effects_registry.py`, `render_presets.py`; tests `test_timeline_ops.py` (13), `test_undo.py` (12), `test_ripple.py` (9), `test_transitions_text.py` (9), `test_keyframes.py` (7), `test_markers.py` (6), `test_subtitles.py` (5), `test_effects_registry.py` (22), `test_render_presets.py` (2). |
| Phase A (FFmpeg fix) | **Implemented + tested** | `src/utils/ffmpeg_manager.py`, `src/ui/dialogs.py:FFmpegSettingsDialog`, `tests/test_core/test_ffmpeg_manager.py` (11) and `test_export_functional.py` (10). |
| Phase B (functional export panel / UI) | **Implemented, GUI runtime NOT VERIFIED** | `src/ui/main_window.py` dock layout, `theme.qss`, `src/ui/panels/workspace.py`; static UI tests in `tests/test_ui/test_wiring.py`. |
| Phase 3A (sequence rendering) | **Implemented + real-render tested** | `src/core/sequence_renderer.py`, `SequenceRenderWorker` in `src/utils/ffmpeg.py:591`; `tests/test_core/test_sequence_renderer.py` (13) verifies MP4 output with ffprobe/frame colors/volume. |
| Phase 3B (timeline editing/preview polish) | **Implemented in logic; GUI NOT VERIFIED** | `src/core/media_cache.py`, `src/core/timeline_ops.py:22-75`, `src/ui/panels/timeline.py:308-737`, `src/ui/player.py:165`; `tests/test_core/test_timeline_interaction.py` (18). |
| Phase 3C | **NOT STARTED** (this audit is read-only) | no Phase 3C source or tests present. |

---

## 6. Verified features

All items below are verified by executed tests in this environment unless noted.

* **FFmpeg detection/configuration:** `FFmpegManager` resolves config/env/bundle/PATH and verifies with `ffmpeg -version`/`ffprobe -version` (`src/utils/ffmpeg_manager.py:72-99,178-252`). Evidence: `test_ffmpeg_manager.py` 11/11 passed, including missing-binary error text and persisted config reload.
* **Export command generation:** resolution, fps, preset, speed, volume, text, timing, grade, chroma, encoder preset/bitrates are mapped in `export_kwargs()` and `build_command()` (`src/utils/ffmpeg.py:62-80,51-177`). Evidence: `test_export_functional.py` 10/10.
* **Single-source real MP4 export:** real FFmpeg rendered H.264/AAC MP4 with effects and proxy media in earlier verification; automated evidence `test_export_functional.py:test_real_mp4_export` passes with FFmpeg on PATH.
* **Timeline sequence rendering:** two-clip join, three-clip order, trims, speed, gaps, audio sync, multi-video-track overlay, crossfade transition, cancellation, missing media, per-clip text. Evidence: `test_sequence_renderer.py` 13/13 with FFmpeg; ffprobe duration/frame RGB/`mean_volume` assertions in that file.
* **Timeline edit geometry:** snap/move/trim/ripple/razor/overlap helpers (`src/core/timeline_ops.py`) — `test_timeline_ops.py`, `test_ripple.py` pass.
* **Undo/redo + persistence:** `TimelineState` snapshots and `.tvs` JSON round-trip including `hidden_tracks` and `view` — `test_undo.py`, `test_project_file.py`, `test_timeline_interaction.py::TestPersistence` pass.
* **Frame math and anchored zoom:** `timeline_ops.py:22-75` — `test_timeline_interaction.py::TestFrameAccuracy`, `TestZoomAndScroll` pass.
* **Real thumbnails/waveforms:** `MediaAssetCache.thumbnails()` produces real JPEG frames and caches them; `waveform()` produces real PCM peaks and caches JSON. Evidence: `test_timeline_interaction.py::TestMediaAssets` 5/5 with FFmpeg (these tests skipped without FFmpeg).
* **Test suite preservation:** 277 tests discovered; no failing tests in any run (see §9).

---

## 7. Partially implemented features

| Feature | Actual state | File evidence |
|---|---|---|
| Preview/playback | Source and Program monitors use `QMediaPlayer`; Program Monitor is a separate single-file player. No timeline-composited preview, no decoded-frame pipeline. | `src/ui/panels/monitor.py:258-285`, `src/ui/player.py:140-158` |
| Multi-track preview compositing | Exists **only in the exported MP4** via `overlay` filters; live preview does not composite tracks. | `src/core/sequence_renderer.py:327-340` |
| Audio preview mixing | Exported audio uses `amix`/`adelay` (`src/core/sequence_renderer.py:345-363`); live preview has one `QAudioOutput` per player, no timeline audio mix. | `src/ui/panels/monitor.py:260-268` |
| Transitions | Only crossfade/dissolve; `xfade` is applied only when all video clips are on one track with consecutive transition definitions; otherwise overlay path ignores transitions. | `src/core/sequence_renderer.py:289-320`, `src/core/transitions.py:9-35` |
| Effects panel | Lists six real export-control shortcuts; does not instantiate custom effects from `EffectRegistry`. | `src/ui/panels/workspace.py:30-46`, `src/ui/main_window.py:99-100` |
| Keyframes/markers/subtitles/viewport/integration modules | Pure core implementations + tests exist; no GUI editing surfaces are wired. | `src/core/{keyframes,markers,subtitles,viewport,integration}.py`; UI grep found no wiring |
| Session persistence | `Session.save_session/load_session` exist but `MainWindow` only uses `project_path`/recent projects; dock geometry/window state persistence is NOT VERIFIED. | `src/app/session.py:71-109`, `src/ui/main_window.py:727-896` |
| Theme polish | Global `theme.qss` uses valid literal colors, but 23 inline `var(--...)` declarations remain in panels; Qt ignores them. Visual impact NOT VERIFIED. | `src/ui/panels/{export_panel,monitor,media_bin}.py` |

---

## 8. Missing features

NOT IMPLEMENTED / NOT VERIFIED in the current tree:

1. Frame-accurate preview rendering from the sequence (frame-exact decode, scratch/cache frames, step-by-frame from timeline composition).
2. Live multi-video-track compositing in the Program Monitor.
3. Live multi-audio-track mixing/monitoring.
4. Preview quality settings (proxy/render-res preview toggles exist as export/proxy settings only).
5. GPU-accelerated decoding/preview or measurable performance profiling.
6. Real UI runtime execution — no PySide6 in this environment; all GUI dynamic tests skipped.
7. Windows EXE build/execution — `scripts/build_exe.py` and `talib_video_studio.spec` exist but were not run.
8. Persistent dock layout/window geometry via `Session`.
9. Custom effect plug-ins in the Effects panel; `src/plugins/*` remain empty.
10. Phase 3C features (unknown by definition; no Phase 3C code present).

---

## 9. Test results

Commands executed (read-only; `PYTHONDONTWRITEBYTECODE=1` used to avoid writing bytecode):

```
python3 -m unittest discover -s tests -p "test_*.py"
PYTHONDONTWRITEBYTECODE=1 PATH=/tmp/opencode/ffbin:$PATH python3 -m unittest discover -s tests -p "test_*.py"
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -p "test_*.py"
```

| Run | Result |
|---|---|
| Python 3.12, no FFmpeg on PATH | **Ran 277 tests — OK (skipped=22)** |
| Python 3.12, FFmpeg 6.1.1 on PATH | **Ran 277 tests — OK (skipped=5)** |
| Python 3.14, no FFmpeg on PATH | **Ran 277 tests — OK (skipped=22)** |

Failures: **0**. Errors: **0**.

Skip reasons:
* 5 skips with FFmpeg: all `tests/test_ui/test_wiring.py` dynamic Qt tests (`PySide6 is not installed in this environment`).
* 17 additional skips without FFmpeg: 11 render tests in `test_sequence_renderer.py::TestSequenceRendering`, 1 real MP4 export test in `test_export_functional.py:217`, 5 media-asset tests in `test_timeline_interaction.py::TestMediaAssets`.

FFmpeg-dependent test files: `tests/test_core/test_sequence_renderer.py`, `tests/test_core/test_export_functional.py`, `tests/test_core/test_timeline_interaction.py`. `test_ffmpeg_manager.py` uses fake shell scripts and does not require real FFmpeg.

Test inventory: 27 test modules, 277 test methods; largest modules `test_effects_registry.py` (22), `test_project_file.py` (18), `test_grading_chroma_proxy.py` (18), `test_timeline_interaction.py` (18).

---

## 10. Known bugs

1. **Qt CSS variables ignored:** 23 inline styles use `var(--bg-dark)` etc. (e.g. `src/ui/panels/export_panel.py:85`, `src/ui/panels/monitor.py:109`, `src/ui/panels/media_bin.py:59`). Qt QSS does not support CSS custom properties; those declarations are silently dropped. Visual-only; NOT VERIFIED on Windows.
2. **Core module imports Qt:** `src/core/media.py:15` imports `PySide6.QtGui`, contradicting the "core is Qt-free" convention in `environment_analysis.md:150-155`. Headless users must stub Qt to import it.
3. **Session API unused:** `Session.save_session/load_session` (`src/app/session.py:71-109`) are never called by `MainWindow`; UI/session persistence is partial.
4. **Duplicate zoom implementation:** `src/core/viewport.py:41` defines `zoom_around()` separately from `src/core/timeline_ops.py:55`; the UI uses the latter. Dead/duplicated path.
5. **Transition limitation:** multi-track sequences with transitions fall back to plain overlay with no crossfade (`src/core/sequence_renderer.py:289-320`).
6. **Synchronous asset generation:** thumbnail/waveform extraction runs on first display in `_ensure_assets()` (`src/ui/panels/timeline.py:670`) via subprocess, not in a worker; possible UI hitch with large media.
7. **Unbounded caches:** `_waveform_cache` and `_thumbnail_pixmaps` (`src/ui/panels/timeline.py:378-379`) grow without eviction.
8. **Legacy concat path:** `FFmpegExporter.build_concat_command()` (`src/utils/ffmpeg.py:179`) still exists with hard-coded encoder settings and `-t` after `-i`; not used by the current timeline export path.
9. **`src/app/__init__.py`** advertises a `settings` module that does not exist.
10. **Font portability:** text overlay uses `font='Sans'`; Windows behavior without fontconfig is NOT VERIFIED.

---

## 11. Performance risks

* Timeline `VisualClipItem.paint()` draws all clips; visibility culling only limits asset loading (`src/ui/panels/timeline.py:655-668`), not `QGraphicsItem` scene cost. Thousands of clips may still degrade painting.
* `_snap_points()` builds a list from all clip edges on each drag frame (`src/ui/panels/timeline.py:632-640`).
* Subprocess calls for `has_audio()` (`src/core/sequence_renderer.py:67`) run once per clip per render; no batch ffprobe.
* `MediaAssetCache.thumbnails()` runs one FFmpeg process per thumbnail (`src/core/media_cache.py:86-108`); three per video clip on first view.
* `get_media_info()` calls ffprobe for every import/restore path; no caching.
* GUI responsiveness during export is protected by QThread workers, but media asset generation is not.
* No GPU decode path and no `/dev/dri` in this environment; Windows GPU behavior NOT VERIFIED.

---

## 12. Windows compatibility status

**NOT VERIFIED ON WINDOWS.** No Windows machine, Windows Python, PySide6 wheel, or Qt Multimedia backend was available.

Windows-specific risks:
* PySide6 and PyInstaller are declared but not installed here; the spec (`talib_video_studio.spec`) has not been executed.
* Qt Multimedia codec support (H.264/AAC in MP4) varies by backend; black preview is a documented risk in `docs/deployment.md:76-78`.
* FFmpeg path resolution uses `shutil.which()` plus `os.access(..., X_OK)` (`src/utils/packaging.py:46-55`); `.exe` handling exists but is untested on Windows.
* PyInstaller bundle expects `bin/ffmpeg.exe`/`ffprobe.exe` or PATH (`talib_video_studio.spec:16-23`).
* QSS/dock rendering, `font='Sans'` drawtext, and path separators need real Windows validation.
* `docs/deployment.md:54-72` contains the live GUI + MP4 smoke test procedure; it has not been executed.

---

## 13. Phase 3C readiness assessment

**READY for planning, NOT READY for claims of GUI performance.** Logic foundations are in place and headless-tested: timeline geometry, sequence rendering, frame math, asset caching, project serialization, and worker-based export. The main gap is that the Qt application has never been launched in this environment, so all UI behavior, layout, event handling, and perceived smoothness are unverified.

Recommended definition of done for Phase 3C must include a real Windows launch and interaction test; headless tests alone cannot prove GUI behavior.

---

## 14. Recommended next development steps

1. Establish a Windows validation environment with PySide6 + FFmpeg; run `docs/deployment.md` smoke test and the 5 dynamic UI tests (`tests/test_ui/test_wiring.py`).
2. Profile timeline painting with many clips; add item culling/LOD and move thumbnail/waveform generation to `QThreadPool`/`QRunnable` if hitches appear.
3. Implement a frame-accurate preview path (decoded frame cache / `QVideoFrame` or FFmpeg pipe) if Phase 3C requires true NLE preview rather than `QMediaPlayer` seeking.
4. Wire `EffectRegistry` into `EffectsPanel` and expose custom effect metadata if Phase 3C requires effects beyond export controls.
5. Wire `Session.save_session/load_session` into `MainWindow.closeEvent()`/startup for dock/window persistence.
6. Remove remaining `var(--...)` inline styles or replace with literal QSS colors after Windows visual verification.
7. Unify `viewport.zoom_around` and `timeline_ops.zoom_around`, and consider a single source of truth for view state.
8. Keep all core additions Qt-free and extend `tests/test_core/` before UI wiring.

---

## 15. Exact source files that should be modified in Phase 3C

Depends on the eventual Phase 3C scope; based on discovered gaps, the likely set is:

* `src/ui/panels/timeline.py` — painting/culling/multi-select refinement, preview frame overlay, worker-based asset loading.
* `src/ui/main_window.py` — dock/session persistence, preview synchronization refinement, shortcut wiring.
* `src/ui/player.py` — frame-accurate seek/preview API, optionally decoded-frame output instead of `QMediaPlayer` only.
* `src/ui/panels/monitor.py` — Program Monitor timeline composition/audio mixing preview if required.
* `src/core/media_cache.py` — thread-safe/async asset generation API and cache eviction.
* `src/core/timeline_ops.py` / `src/core/viewport.py` — unify zoom/view math if Phase 3C touches navigation.
* `src/core/sequence_renderer.py` — only if Phase 3C requires multi-track transitions or preview/export parity.
* `src/ui/panels/workspace.py` + `src/core/effects_registry.py` — if custom effects must be exposed.
* `src/app/session.py` + `src/ui/main_window.py` — if session persistence is in scope.
* `src/ui/theme.qss`, `src/ui/panels/export_panel.py`, `src/ui/panels/monitor.py`, `src/ui/panels/media_bin.py` — visual cleanup of remaining `var(--...)` styles.
* New/extended tests under `tests/test_core/` and `tests/test_ui/test_wiring.py`.
* `talib_video_studio.spec` — only if new modules are introduced that need hidden imports.

**No Phase 3C file was modified during this audit.**
