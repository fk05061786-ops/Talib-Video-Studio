# M9 Windows build (reproducible; not a claimed Windows release)

**2026-12-05 update:** the EXE was built and launched on Windows using this
document's steps. See `docs/WINDOWS_FIXES.md`.

The original M9 milestone did **not** verify a Windows EXE on Windows. This
document lets a Windows host reproduce the build. Do not claim Windows success
until the EXE is built **and launched on Windows**.

## Host prerequisites (Windows)

- Windows 10/11 x64.
- Python 3.10+ (`py --version`).
- `pip`. Internet access to install pinned `PySide6>=6.6` + `pyinstaller>=6.0`
  from `requirements.txt` + PyInstaller. **No packages are installed by this
  milestone on the build host here.**
- FFmpeg 6.1 or 9.1 (gpl) `ffmpeg.exe` + `ffprobe.exe`, either on `PATH` or
  copied into `bin\` before building. Recommended for a self-contained app.
  Verify `ffmpeg -version` and `ffprobe -version`.
- Visual C++ Redistributable for Qt. QtMultimedia Windows backend must be
  present in the PySide6 wheel; verify `QMediaPlayer` plays a short mp4.
- Fonts: text overlays now resolve an explicit system font file
  (`resolve_fontfile`) and emit `fontfile=...` to FFmpeg, avoiding the Windows
  `drawtext` crash. Override with `TALIB_FONT_FILE=C:\path\font.ttf` if needed.
  See `docs/WINDOWS_FIXES.md`.

## Reproducible build

```bat
py -3 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install pyinstaller>=6.0

:: full tests on Windows
python -m unittest discover -s tests

:: verify inputs (spec, main.py, theme.qss, .env.hub, requirements.txt)
python -c "from src.utils.packaging import validate_build_inputs; print(validate_build_inputs('.'))"

:: optional bundled FFmpeg
copy "C:\ffmpeg\bin\ffmpeg.exe" bin\ffmpeg.exe
copy "C:\ffmpeg\bin\ffprobe.exe" bin\ffprobe.exe

python scripts\build_exe.py
```

`scripts/build_exe.py` runs `python -m PyInstaller --clean
talib_video_studio.spec`. **Note:** the shipped `build_exe.py` installs
`pyinstaller>=6.0` via pip if missing; pre-install it and review before
running on a restricted host. M9 itself installs nothing.

Expected output: `dist\TalibVideoStudio\TalibVideoStudio.exe`.

## PyInstaller spec notes

- `talib_video_studio.spec` bundles `.env.hub`, `src/ui/theme.qss`, and
  `bin/ffmpeg.exe` / `bin/ffprobe.exe` when present. `hiddenimports` covers
  PySide6 QtCore/QtGui/QtWidgets/QtMultimedia/QtMultimediaWidgets/QtNetwork
  and `src.core.ffmpeg_capabilities`, `src.core.ffmpeg_runner`,
  `src.core.media_probe`, `src.core.render_presets`, etc.
- `icon=None`. Provide a Windows `.ico` and set `icon=str(ROOT / "app.ico")`
  for a branded release. No icon asset ships.
- `src.utils.packaging.find_binary` resolves explicit `FFMPEG_PATH` /
  `FFPROBE_PATH`, bundled `bin\`, `.exe`, then `PATH`.
- `src.utils.packaging.bundle_dir()` uses `sys._MEIPASS` when frozen.

## FFmpeg bundling & resolution order

1. `FFMPEG_PATH` / `FFPROBE_PATH` in `.env.hub` or environment.
2. bundled `bin\ffmpeg.exe` / `bin\ffprobe.exe`.
3. system `PATH`.

## QtMultimedia

PySide6 ships QtMultimedia, but a working Windows backend + codecs are
required for preview/audio. Offscreen Linux tests **do not** verify Windows
playback. Missing backend => "Not available"; export still works if FFmpeg
is present.

## Runtime resource paths

Theme `src/ui/theme.qss`, `.env.hub`, `bin/`, `effects/` resolve relative to
`bundle_dir()`. FFmpeg/ffprobe resolve at runtime; missing binaries show a
clear error ("FFmpeg binary not found", set `FFMPEG_PATH` or add `bin\`).

## Windows smoke test

Run `docs/deployment.md` §5 on Windows. See
`docs/M9_RELEASE_CHECKLIST.md`.
