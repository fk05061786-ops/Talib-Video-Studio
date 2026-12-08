"""Qt-free FFmpeg process runner with cancellable, atomic output.

The runner keeps FFmpeg's stderr in a bounded buffer, polls cancellation
independently of FFmpeg's output (so a silent FFmpeg can still be cancelled),
and finalizes the render atomically: FFmpeg writes to a sibling ``.part``
file that keeps the real suffix, and the file is moved onto the final path
only after FFmpeg succeeded.
"""

from __future__ import annotations

import os
import queue
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

_TIME_RE = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")
_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")

STDERR_LIMIT = 200
_ERROR_LINES = 40

#: Upper bound for any single subprocess wait. Shutdown must never hang on
#: a stuck FFmpeg child: every wait is capped at this many seconds and a
#: process that ignores termination is killed instead of blocking forever.
PROCESS_WAIT_TIMEOUT_SEC = 3.0


def no_window_creationflags() -> int:
    """Creation flags that stop a child console window on Windows.

    The packaged app is a windowed EXE (``console=False``), so every
    ffmpeg/ffprobe child would otherwise flash its own black console
    window (visible on every scrub/seek/export). Every subprocess spawn
    in ``src`` must pass ``creationflags=no_window_creationflags()``;
    returns 0 on other platforms where the flag does not apply.
    """
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def _hms_to_seconds(match: re.Match) -> float:
    return (
        int(match.group(1)) * 3600
        + int(match.group(2)) * 60
        + float(match.group(3))
    )


def parse_ffmpeg_duration(line: str) -> Optional[float]:
    """Extract the total duration from an FFmpeg progress line, if present."""
    match = _DURATION_RE.search(line)
    return _hms_to_seconds(match) if match else None


def parse_ffmpeg_progress(line: str, total_sec: Optional[float]) -> Optional[Tuple[int, str]]:
    """Return ``(percent, status)`` for a progress line, or ``None``."""
    match = _TIME_RE.search(line)
    if match is None:
        return None
    current = _hms_to_seconds(match)
    percent = 0
    if total_sec and total_sec > 0:
        percent = max(0, min(99, int(current / total_sec * 100)))
    return percent, line.strip()


def format_elapsed(seconds: float) -> str:
    """Format a duration as ``M:SS``."""
    total = max(0, int(seconds))
    return f"{total // 60}:{total % 60:02d}"


def estimate_eta(percent: int, elapsed: float) -> Optional[float]:
    """Estimate remaining seconds from progress percentage, or ``None``."""
    if percent <= 0 or percent >= 100 or elapsed <= 0:
        return None
    return elapsed * (100 - percent) / percent


def format_progress_status(progress: "Progress") -> str:
    """Format a progress update as ``12% | elapsed 0:05 | ETA 0:12``."""
    text = f"{progress.percent}% | elapsed {format_elapsed(progress.elapsed)}"
    eta = progress.eta
    if eta is not None:
        text += f" | ETA {format_elapsed(eta)}"
    return text


def temp_output_path(output: Path) -> Path:
    """Return the sibling temp path used while rendering *output*.

    The real suffix is preserved so FFmpeg can infer the muxer; outputs
    with no suffix fall back to ``.mp4`` for the temporary render.
    """
    suffix = output.suffix
    # Preserve a single real output suffix for muxer inference; no-suffix
    # outputs fall back to .mp4. Avoid ".." and empty stems on odd names.
    if not suffix or suffix == ".":
        temp_suffix = ".mp4"
    else:
        temp_suffix = suffix
    stem = output.stem or output.name or "export"
    stem = stem.rstrip(".") or "export"
    # Multi-dot names (out.tar.gz): keep FFmpeg's muxer inference honest by
    # using only the final suffix for the temp file.
    return output.with_name(stem + ".part" + temp_suffix)


def _output_index(cmd: Sequence[str], target: Path) -> int:
    """Return the index of the output argument inside *cmd*, or -1."""
    wanted = os.path.normpath(str(target))
    # Prefer the last match: outputs are appended last; a first match could
    # be an input that happens to share the output path.
    for index in range(len(cmd) - 1, -1, -1):
        if os.path.normpath(str(cmd[index])) == wanted:
            return index
    last = len(cmd) - 1
    if last >= 0 and not str(cmd[last]).startswith("-"):
        return last
    return -1


@dataclass
class Progress:
    """One progress update from a running FFmpeg process."""

    percent: int
    line: str
    elapsed: float
    total_sec: float

    @property
    def eta(self) -> Optional[float]:
        return estimate_eta(self.percent, self.elapsed)


@dataclass
class FFmpegResult:
    """Outcome of a finished FFmpeg run."""

    ok: bool
    message: str
    elapsed: float = 0.0
    stderr_tail: List[str] = field(default_factory=list)
    cancelled: bool = False


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def wait_bounded(
    process: subprocess.Popen, timeout: float = PROCESS_WAIT_TIMEOUT_SEC
) -> Optional[int]:
    """Wait for *process* with a hard time bound, killing it on expiry.

    Each individual ``wait`` call lasts at most *timeout* seconds. A
    process that does not exit in time is killed and waited on once more
    (again bounded); if it still has not exited, ``None`` is returned so
    callers move on instead of blocking forever (e.g. during app close).
    """
    try:
        return process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            pass
        try:
            return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None


def _terminate(process: subprocess.Popen) -> None:
    """Stop FFmpeg, escalating to a kill when it ignores the terminate."""
    try:
        process.terminate()
    except OSError:
        return
    wait_bounded(process)


def _close_output(process: subprocess.Popen, reader: threading.Thread) -> None:
    """Drain and close FFmpeg's stderr pipe."""
    reader.join(timeout=2)
    if process.stderr is not None:
        try:
            process.stderr.close()
        except OSError:
            pass




def _output_equals_input(cmd: Sequence[str], target: Path) -> bool:
    """Return whether any ``-i`` input is the same path as *target*."""
    wanted = os.path.normpath(str(target))
    for i, part in enumerate(cmd):
        if part == "-i" and i + 1 < len(cmd):
            if os.path.normpath(str(cmd[i + 1])) == wanted:
                return True
    return False

def run_ffmpeg(
    cmd: Sequence[str],
    output_path: str | Path,
    total_sec: float = 0.0,
    on_progress: Optional[Callable[[Progress], None]] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
    success_message: str = "Export completed successfully.",
) -> FFmpegResult:
    """Run *cmd*, writing to *output_path* atomically.

    The command must reference *output_path* as one of its arguments; the
    runner redirects it to a temporary ``.part`` file and moves the finished
    render onto *output_path* with ``os.replace``.
    """
    target = Path(output_path)
    temp = temp_output_path(target)
    _remove(temp)
    substituted = list(cmd)
    index = _output_index(substituted, target)
    if index < 0:
        return FFmpegResult(False, "FFmpeg command has no output file.")
    if _output_equals_input(substituted, target):
        return FFmpegResult(False, "Output path must differ from input path.")
    substituted[index] = str(temp)

    try:
        process = subprocess.Popen(
            substituted,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            creationflags=no_window_creationflags(),
        )
    except FileNotFoundError:
        return FFmpegResult(
            False, f"FFmpeg binary not found: '{substituted[0]}'."
        )
    except OSError as exc:
        return FFmpegResult(False, f"Could not start FFmpeg: {exc}")

    lines: "queue.Queue[Optional[str]]" = queue.Queue()

    def _read_stderr() -> None:
        try:
            assert process.stderr is not None
            for raw in process.stderr:
                lines.put(raw.rstrip())
        except (OSError, ValueError):
            pass
        finally:
            lines.put(None)

    reader = threading.Thread(target=_read_stderr, daemon=True)
    reader.start()

    tail: List[str] = []
    total = float(total_sec or 0.0)
    started = time.monotonic()
    cancelled = False
    while True:
        if should_cancel is not None and should_cancel():
            cancelled = True
            break
        try:
            line = lines.get(timeout=0.05)
        except queue.Empty:
            continue
        if line is None:
            break
        tail.append(line)
        if len(tail) > STDERR_LIMIT:
            tail.pop(0)
        if not total:
            parsed = parse_ffmpeg_duration(line)
            if parsed:
                total = parsed
        if on_progress is not None:
            progress = parse_ffmpeg_progress(line, total)
            if progress is not None:
                on_progress(
                    Progress(
                        percent=progress[0],
                        line=progress[1],
                        elapsed=time.monotonic() - started,
                        total_sec=total,
                    )
                )

    elapsed = time.monotonic() - started
    if cancelled:
        _terminate(process)
        _close_output(process, reader)
        _remove(temp)
        return FFmpegResult(
            False, "Export cancelled by user.", elapsed, tail, cancelled=True
        )

    returncode = wait_bounded(process)
    _close_output(process, reader)
    if returncode is None:
        _remove(temp)
        return FFmpegResult(
            False,
            "FFmpeg did not exit after finishing; it was killed.",
            elapsed,
            tail,
        )
    if returncode != 0:
        _remove(temp)
        details = "\n".join(tail[-_ERROR_LINES:]).strip()
        return FFmpegResult(
            False, details or "FFmpeg reported an error.", elapsed, tail
        )
    if not temp.exists() or temp.stat().st_size == 0:
        _remove(temp)
        return FFmpegResult(
            False, "FFmpeg finished but no output file was produced.", elapsed, tail
        )
    try:
        os.replace(temp, target)
    except OSError as exc:
        _remove(temp)
        return FFmpegResult(
            False, f"Could not finalize output file: {exc}", elapsed, tail
        )
    return FFmpegResult(True, success_message, elapsed, tail)


__all__ = [
    "FFmpegResult",
    "Progress",
    "estimate_eta",
    "format_elapsed",
    "format_progress_status",
    "parse_ffmpeg_duration",
    "parse_ffmpeg_progress",
    "run_ffmpeg",
    "temp_output_path",
]
