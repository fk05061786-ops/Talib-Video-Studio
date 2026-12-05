"""Benchmark the export engine: wall time, throughput and peak memory.

Runs the real export path (``FFmpegExporter``) for one or more render presets
and prints a small report. Peak memory comes from ``resource.getrusage`` for
child processes, so no external profiler is needed.

Usage::

    python3 scripts/benchmark_export.py --duration 5 --presets youtube_720p
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

try:
    import resource
except ImportError:  # pragma: no cover - Windows has no resource module
    resource = None

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _stub_qt_core() -> None:
    """Allow the benchmark to run without PySide6 installed."""
    if "PySide6.QtCore" in sys.modules:
        return
    try:
        import PySide6.QtCore  # noqa: F401

        return
    except ImportError:
        pass
    qt_core = types.ModuleType("PySide6.QtCore")

    class _QThread:
        def __init__(self, parent=None):
            pass

    class _Signal:
        def __init__(self, *args, **kwargs):
            pass

        def connect(self, *args, **kwargs):
            pass

        def emit(self, *args, **kwargs):
            pass

    qt_core.QThread = _QThread
    qt_core.Signal = _Signal
    qt_package = types.ModuleType("PySide6")
    qt_package.QtCore = qt_core
    sys.modules["PySide6"] = qt_package
    sys.modules["PySide6.QtCore"] = qt_core


_stub_qt_core()

from src.core.render_presets import PRESETS, preset_to_export_settings  # noqa: E402
from src.utils.ffmpeg import FFmpegExporter, export_kwargs  # noqa: E402


def peak_child_rss_mb() -> float:
    """Return the peak RSS of terminated child processes in MiB."""
    if resource is None:
        return 0.0
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    # Linux reports kilobytes, macOS reports bytes.
    return usage.ru_maxrss / 1024.0


def make_source(path: Path, duration: float, ffmpeg_bin: str) -> None:
    """Render a synthetic source clip with a moving picture and a tone."""
    subprocess.run(
        [
            ffmpeg_bin, "-y", "-v", "error",
            "-f", "lavfi", "-i",
            f"testsrc=duration={duration}:size=1920x1080:rate=30",
            "-f", "lavfi", "-i",
            f"sine=frequency=440:duration={duration}",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(path),
        ],
        check=True,
    )


def run_preset(
    preset_key: str,
    source: Path,
    workdir: Path,
    ffmpeg_bin: str,
) -> dict:
    """Render one preset and measure the result."""
    settings = preset_to_export_settings(preset_key) or {}
    settings["preset"] = preset_key
    kwargs = export_kwargs(settings)
    output = workdir / f"{preset_key}{_suffix(settings)}"
    exporter = FFmpegExporter(ffmpeg_bin)
    started = time.monotonic()
    ok, message = exporter.export_video(
        source,
        output,
        **kwargs,
    )
    elapsed = time.monotonic() - started
    if not ok:
        return {"preset": preset_key, "ok": False, "message": message}
    size = output.stat().st_size
    return {
        "preset": preset_key,
        "ok": True,
        "seconds": elapsed,
        "size_mb": size / (1024 * 1024),
        "speed": size / (1024 * 1024) / elapsed if elapsed > 0 else 0.0,
    }


def _suffix(settings: dict) -> str:
    container = str(settings.get("container") or "mp4")
    return f".{container}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=float, default=5.0)
    parser.add_argument(
        "--presets", nargs="*", default=["youtube_720p", "youtube_1080p"]
    )
    parser.add_argument("--ffmpeg", default=shutil.which("ffmpeg") or "ffmpeg")
    parser.add_argument("--source", default="")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        source = Path(args.source) if args.source else workdir / "source.mp4"
        if not args.source:
            make_source(source, args.duration, args.ffmpeg)
        print(f"source: {source} ({source.stat().st_size / 1024:.0f} KiB)")
        print(f"{'preset':<16}{'time':>8}{'size':>10}{'MB/s':>9}")
        for key in args.presets:
            if key not in PRESETS:
                print(f"unknown preset: {key}")
                continue
            result = run_preset(key, source, workdir, args.ffmpeg)
            if not result["ok"]:
                print(f"{key:<16}failed: {result['message'][:60]}")
                continue
            print(
                f"{key:<16}{result['seconds']:>7.2f}s"
                f"{result['size_mb']:>9.1f}M{result['speed']:>8.1f}"
            )
        print(f"peak child RSS (all renders): {peak_child_rss_mb():.0f} MiB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
