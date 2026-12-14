# Talib Video Studio

## Download & Install (Windows 10/11)

No Python or FFmpeg required — the installer bundles everything.

**Download:** [Talib Video Studio — latest release](https://github.com/fk05061786-ops/Talib-Video-Studio/releases/latest)

1. **Download Setup.exe** — open the [latest GitHub Release](https://github.com/fk05061786-ops/Talib-Video-Studio/releases/latest) and download `TalibVideoStudio_Setup_v1.0.0.exe`.
2. **Run Installer** — double-click the downloaded `Setup.exe` and follow the setup wizard (installs to `C:\Program Files\Talib Video Studio`).
3. **Launch from Desktop** — start Talib Video Studio from the Desktop (or Start Menu) shortcut.

Desktop video editor built with PySide6 and FFmpeg. This copy is installed at
`C:\Users\asus\MasterWorkspace\projects\Talib-Video-Studio-main` and has been
prepared to run on Windows.

## Requirements

- Windows 10/11 x64
- Python 3.10+ (tested with Python 3.12)
- FFmpeg and ffprobe on `PATH`, or placed in `bin\` in this folder
- PySide6 (installed in `.venv`) — the only runtime dependency
  (`requirements.txt`); build/test tools are in `requirements-dev.txt`

Check FFmpeg:

```bat
ffmpeg -version
ffprobe -version
```

## Run

From this folder:

```bat
run.bat
```

Or directly:

```bat
.venv\Scripts\python.exe src\main.py
```

## Fresh setup

```bat
"C:\Users\asus\AppData\Local\Programs\Python\Python312\python.exe" -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
run.bat
```

For building the EXE or running the tests, install the dev requirements
instead (adds PyInstaller and pytest; not needed at runtime):

```bat
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

To use a specific font for text overlays, set `TALIB_FONT_FILE` to a `.ttf` or
`.otf` path before launching. Otherwise the app resolves a system font
automatically, which avoids the Windows FFmpeg `drawtext` crash caused by a
missing `fontfile`.

## Tests

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

Expected on this machine: **673 tests ran, 0 failures, 16 skipped**
(unittest; pytest reports the same suite as 657 passed + 16 skipped).
The skipped tests use POSIX shell-script fake executables and cannot run
on Windows.

## Build a Windows EXE

```bat
.venv\Scripts\python.exe scripts\build_exe.py
```

Output: `dist\TalibVideoStudio\TalibVideoStudio.exe`.

This was built and launch-tested on Windows on 2026-12-08 (Verify 4
rebuild with app icon + version info; see `WINDOWS_PROGRESS.md`).
To make the build
self-contained, copy `ffmpeg.exe` and `ffprobe.exe` into `bin\` before
building. Otherwise the EXE uses the system `PATH`.

FFmpeg resolution order at runtime (`src/utils/packaging.py`):
`FFMPEG_PATH`/`FFPROBE_PATH` config or environment first, then a bundled
`bin\ffmpeg.exe`/`bin\ffprobe.exe` next to the EXE, then `PATH`. The
binaries are git-ignored (full static builds are ~220 MB each), so place
them locally only when you want a self-contained EXE; the spec bundles
them under `bin\` automatically when they are present at build time.

## Notes and known limitations

- Text overlays and preview/export text now use an explicit `fontfile`, fixing
  the FFmpeg access violation on Windows.
- Project paths are saved with forward slashes, so `.tvs` files move between
  Windows, macOS, and Linux.
- Bundled `.env.hub` was written for Termux; `$HOME`/`${HOME}` values are now
  expanded at startup. It is still optional and only supplies defaults.
- Timeline thumbnails and waveforms are generated on a background thread pool,
  so adding/scrubbing clips no longer waits for FFmpeg.
- The original zip contained three junk/placeholder files. They were moved to
  `docs\zip_artifacts\` instead of being run or trusted:
  `s and cleanup_`, `opencode.json`, and `HUB_CONTEXT.md`.
- No live multi-track preview compositing; transitions support crossfade on a
  single track. Keyframes, markers, and subtitles are not fully wired to the
  GUI. See `docs\TALIB_VIDEO_STUDIO_COMPLETE_PROJECT_AUDIT.md`.
- No app icon or bundled FFmpeg ships with this copy.
