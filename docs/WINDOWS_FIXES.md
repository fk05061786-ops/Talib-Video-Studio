# Windows fixes applied (2026-12-05)

This document records the fixes made to the imported
`Talib-Video-Studio-main` copy at
`C:\Users\asus\MasterWorkspace\projects\Talib-Video-Studio-main`.

## 1. Critical: FFmpeg `drawtext` crash on Windows

**Symptom:** preview/export of text overlays aborted with Windows exit code
`3221225477` (`0xC0000005`) and `Fontconfig error: Cannot load default config
file: File not found`.

**Cause:** `src/core/text_styles.py::build_drawtext()` never emitted a
`fontfile`, and the `TextStyle.font` default (`"Sans"`) was unused. FFmpeg 9.1
on Windows crashes when `drawtext` has no explicit font file.

**Fix:**

- Added cross-platform font discovery (`resolve_fontfile`) for Windows, macOS,
  and Linux, with `TALIB_FONT_FILE` as an override.
- `build_drawtext()` now appends `fontfile='C\:/WINDOWS/Fonts/arial.ttf'`
  (quoted; colons escaped) when a font is resolved.
- Bold styles still append the legacy `fontweight=bold`; the export path strips
  it after the explicit bold font has been selected.
- The legacy raw `text_overlay` branch in `src/utils/ffmpeg.py` now uses the
  same `build_drawtext()` path.

Verified against FFmpeg 9.1: the generated command returns `rc 0` and renders
white text (centre pixel is anti-aliased grey, so tests sample a small patch).

## 2. Cross-platform project paths

`src/core/project_file.py` now serializes `Path` values with
`Path.as_posix()`. A project saved on Windows stores `media/clip.mp4` instead
of `media\clip.mp4`, so it reloads on Windows, macOS, and Linux.

## 3. Termux environment defaults

`src/main.py::_load_env_hub()` expands `$HOME` and `${HOME}` to
`Path.home()` and then calls `os.path.expandvars()`. The bundled `.env.hub`
was written for Termux and previously left literal `$HOME/...` values on
Windows. The file is optional; FFmpeg still resolves from `PATH` or `bin\`.

## 4. Test suite portability

- Added `POSIX_ONLY` skips for tests that create `#!/bin/sh` fake executables;
  these cannot run on Windows (`WinError 193`).
- `test_find_binary_on_path` now creates `ffprobe.exe` on Windows and compares
  paths case-insensitively.
- Path assertions use `Path(...)` instead of literal POSIX strings.
- The text preview test samples a patch around the centre instead of one
  anti-aliased pixel.
- Added a regression test that `build_drawtext()` emits an explicit
  `fontfile` when a system font is available.

Result at the time: **515 tests, 0 failures, 20 skipped** with
`QT_QPA_PLATFORM=offscreen`. The skips are POSIX-only fake-binary tests
(16 on the current suite — 4 of the original 20 were since replaced by
Windows equivalents).

## 5. Packaging/content cleanup

- Moved the accidental `less` pager dump (`s and cleanup_`), the broken
  `opencode.json` (Termux path, not JSON), and the placeholder
  `HUB_CONTEXT.md` (Termux path) to `docs/zip_artifacts/`.
- Kept `.env.hub` because the build validator and PyInstaller spec require it.
- Added `.venv/`, generated test logs, and `docs/zip_artifacts/` to
  `.gitignore`.
- Added `README.md` and `run.bat`.
- Removed the unused `escape_drawtext` import from `src/utils/ffmpeg.py`.

## 6. Non-blocking timeline assets

Timeline thumbnails and audio waveforms were generated synchronously inside
`TimelinePanel._ensure_assets`, which blocked the GUI while FFmpeg ran.

- `_AssetWorker` (`QRunnable`) now generates one waveform or thumbnail set on
  a `QThreadPool` (maximum two threads).
- Workers return file paths/peak data only; `QPixmap` creation and all widget
  updates happen in the GUI thread through the `ready` signal.
- Pending keys suppress duplicate jobs, and an epoch counter drops results
  from a previous `set_asset_bins()` call.
- `test_wiring` now checks the worker-based `_ensure_assets` path instead of
  the old direct `_asset_cache` calls.

Verified with a deliberately blocking fake cache: `add_clip_to_timeline()`
returned in 0.0012 s while the worker was blocked, and the result was applied
after unblocking. Full suite at the time: **515 tests, 0 failures, 20 skipped**
(16 skips remain on the current suite; see `WINDOWS_PROGRESS.md`).

## 7. Remaining known limitations

These are pre-existing product limitations, not installation failures:

- Live preview compositing exists (`PreviewEngine` composed preview with
  `overlay`); playback frame cadence on large clips is still slow
  (see A5/B2 notes in `WINDOWS_PROGRESS.md`).
- Transitions support crossfade on a single track only.
- Keyframes, markers, and subtitles are not fully wired to the GUI.
- Thumbnail/waveform pixmap caches are bounded (LRU, Media Bin item);
  disk cache prunes at 256 dirs / 512 files.
- No app icon. Bundled FFmpeg ships only when `bin\ffmpeg.exe` /
  `bin\ffprobe.exe` are present at build time (the current `dist` build
  includes them; the repo `bin\` folder itself carries just `.gitkeep`).
