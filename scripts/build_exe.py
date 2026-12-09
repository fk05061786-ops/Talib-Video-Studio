"""Windows build script for Talib Video Studio.

Validates inputs, ensures PyInstaller is available, and runs the spec file
from the project root. Run from anywhere with::

    python scripts/build_exe.py

The spec bundles ``bin\\ffmpeg.exe`` / ``bin\\ffprobe.exe`` only when they
exist, so this script refuses to build without them by default instead of
silently shipping an EXE with no bundled FFmpeg. Options:

* ``--copy-ffmpeg-from <path>`` — copy ``ffmpeg.exe``/``ffprobe.exe`` from
  *path* (a folder containing them, a ``bin`` subfolder's parent, or an
  ``ffmpeg.exe`` file) into ``bin\\``, build, then remove the copied files
  again so ``bin\\`` returns to its previous state. Files already present
  in ``bin\\`` are kept.
* ``--allow-no-ffmpeg`` — build anyway without bundled FFmpeg (dev/CI
  only; the resulting EXE will need FFmpeg on PATH).
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Union

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.utils.packaging import (  # noqa: E402
    build_output_path,
    pyinstaller_command,
    validate_build_inputs,
)

BIN_DIR = ROOT / "bin"
REQUIRED_BINARIES = ("ffmpeg.exe", "ffprobe.exe")


def missing_bundled(bin_dir: Union[str, Path, None] = None) -> List[str]:
    """Return bundled FFmpeg binary names missing from *bin_dir*."""
    directory = Path(bin_dir) if bin_dir is not None else BIN_DIR
    return [name for name in REQUIRED_BINARIES if not (directory / name).is_file()]


def resolve_ffmpeg_source(source: Union[str, Path]) -> Path:
    """Resolve *source* to the folder holding both FFmpeg executables.

    Accepts the folder containing ``ffmpeg.exe``, its parent (with a
    ``bin`` subfolder), or an ``ffmpeg.exe``/``ffprobe.exe`` file itself.
    Raises :class:`ValueError` with a plain message when either binary is
    not there.
    """
    path = Path(source).expanduser()
    if not path.exists():
        raise ValueError(f"FFmpeg source not found: {path}")
    if path.is_file():
        if path.name.lower() not in REQUIRED_BINARIES:
            raise ValueError(
                f"expected an ffmpeg.exe/ffprobe.exe file, got: {path}"
            )
        directory = path.parent
    elif (path / "ffmpeg.exe").is_file():
        directory = path
    elif (path / "bin" / "ffmpeg.exe").is_file():
        directory = path / "bin"
    else:
        directory = path
    missing = [
        name for name in REQUIRED_BINARIES if not (directory / name).is_file()
    ]
    if missing:
        raise ValueError(
            f"FFmpeg source {directory} is missing: {', '.join(missing)} "
            f"(ffmpeg.exe and ffprobe.exe both required)"
        )
    return directory


def copy_ffmpeg_from(
    source: Union[str, Path], bin_dir: Union[str, Path, None] = None
) -> List[Path]:
    """Copy both FFmpeg binaries into *bin_dir*; return newly copied paths.

    Binaries already present in *bin_dir* are kept as-is (never
    overwritten, never returned as copied), so cleanup only ever removes
    files this call actually placed there.
    """
    directory = Path(bin_dir) if bin_dir is not None else BIN_DIR
    source_dir = resolve_ffmpeg_source(source)
    directory.mkdir(parents=True, exist_ok=True)
    copied: List[Path] = []
    for name in REQUIRED_BINARIES:
        dest = directory / name
        if dest.is_file():
            print(f"bundled {name} already present in bin\\, keeping existing")
            continue
        shutil.copy2(source_dir / name, dest)
        copied.append(dest)
        print(f"copied {name} -> {dest}")
    return copied


def _clean_copied(copied: Sequence[Path]) -> None:
    for dest in copied:
        dest.unlink(missing_ok=True)
    if copied:
        print("bin\\ cleaned: copied FFmpeg files removed")


def _run_pyinstaller() -> bool:
    """Run the actual PyInstaller build; return ``True`` on success."""
    print(f"Project root: {ROOT}")
    missing = validate_build_inputs(ROOT)
    if missing:
        print("Cannot build — missing required files:")
        for name in missing:
            print(f"  - {name}")
        return False

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("Installing PyInstaller...")
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "pyinstaller>=6.0"],
            cwd=ROOT,
            check=False,
        )
        if result.returncode != 0:
            print("Failed to install PyInstaller.")
            return False

    command = pyinstaller_command(ROOT)
    print("Running: " + " ".join(command))
    result = subprocess.run(command, cwd=ROOT, check=False)
    if result.returncode != 0:
        print(f"PyInstaller failed with exit code {result.returncode}.")
        return False

    executable = build_output_path(ROOT)
    if not executable.exists():
        print(f"Build finished but no executable was found at {executable}")
        return False
    print(f"Build complete: {executable}")
    return True


def build_windows_exe(
    *,
    allow_no_ffmpeg: bool = False,
    copy_from: Optional[Union[str, Path]] = None,
    bin_dir: Union[str, Path, None] = None,
    build_fn: Optional[Callable[[], bool]] = None,
) -> bool:
    """Build the standalone executable; return ``True`` on success.

    Unless *allow_no_ffmpeg* is set, the build is refused (without
    invoking PyInstaller at all) when ``ffmpeg.exe``/``ffprobe.exe`` are
    absent from ``bin\\``. With *copy_from*, the binaries are copied into
    ``bin\\`` first and the copies are removed again afterwards — also
    when the build fails.
    """
    directory = Path(bin_dir) if bin_dir is not None else BIN_DIR
    copied: List[Path] = []
    try:
        if copy_from is not None:
            try:
                copied = copy_ffmpeg_from(copy_from, directory)
            except (OSError, ValueError) as exc:
                print(f"Cannot build — {exc}", file=sys.stderr)
                return False

        missing = missing_bundled(directory)
        if missing and not allow_no_ffmpeg:
            print(
                "ERROR: bundled ffmpeg missing: "
                + ", ".join(missing)
                + f" not found in {directory}",
                file=sys.stderr,
            )
            print(
                "bundled ffmpeg missing: bin\\ mein copy karo ya "
                "--allow-no-ffmpeg chalao.",
                file=sys.stderr,
            )
            print(
                'Hint: python scripts\\build_exe.py --copy-ffmpeg-from '
                '"<folder jahan ffmpeg.exe aur ffprobe.exe hain>"',
                file=sys.stderr,
            )
            return False
        if missing:
            print(
                "WARNING: building without bundled FFmpeg "
                f"(missing: {', '.join(missing)}); the EXE will need "
                "FFmpeg on PATH.",
                file=sys.stderr,
            )

        return (build_fn or _run_pyinstaller)()
    finally:
        _clean_copied(copied)


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    build_fn: Optional[Callable[[], bool]] = None,
) -> int:
    parser = argparse.ArgumentParser(
        description="Build TalibVideoStudio.exe (requires bundled FFmpeg "
        "in bin\\ unless --allow-no-ffmpeg is given)."
    )
    parser.add_argument(
        "--allow-no-ffmpeg",
        action="store_true",
        help="build even when bin\\ has no ffmpeg.exe/ffprobe.exe",
    )
    parser.add_argument(
        "--copy-ffmpeg-from",
        metavar="PATH",
        default=None,
        help="folder (or ffmpeg.exe file) holding ffmpeg.exe+ffprobe.exe; "
        "copies them into bin\\ for the build, then cleans bin\\ back",
    )
    args = parser.parse_args(argv)
    ok = build_windows_exe(
        allow_no_ffmpeg=args.allow_no_ffmpeg,
        copy_from=args.copy_ffmpeg_from,
        build_fn=build_fn,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
