"""Tal Video Studio — main entry point.

Loads ``.env.hub`` (repo root or PyInstaller bundle), resolves FFmpeg
binaries, applies the bundled stylesheet, and displays :class:`MainWindow`.
Top-level errors are logged to a file next to the working directory.
"""

from __future__ import annotations

import faulthandler
import logging
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QObject, Signal, qInstallMessageHandler

# Ensure the project root is importable when launched as ``python src/main.py``.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from src.ui.main_window import MainWindow
from src.ui.colors import expand
from src.app.startup import init_effect_registry
from src.utils.packaging import bundle_dir
from src.utils.ffmpeg_manager import FFmpegManager

logger = logging.getLogger(__name__)
ENV_HUB_PATH = os.path.join(_PROJECT_ROOT, ".env.hub")
ERROR_LOG_NAME = "talib_video_studio_error.log"
FAULTHANDLER_LOG_NAME = "talib_video_studio_faulthandler.log"

# Kept open for the process lifetime so faulthandler never writes to a
# closed file object.
_FAULTHANDLER_FILE = None

# QtMsgType numeric values (qglobal.h): Debug=0, Warning=1, Critical=2,
# Fatal=3, Info=4, System=5. Info is 4, NOT 1.
_QT_MESSAGE_NAMES = {
    0: "QtDebugMsg",
    1: "QtWarningMsg",
    2: "QtCriticalMsg",
    3: "QtFatalMsg",
    4: "QtInfoMsg",
    5: "QtSystemMsg",
}
_QT_MESSAGE_LEVELS = {
    0: logging.DEBUG,
    1: logging.WARNING,
    2: logging.ERROR,
    3: logging.CRITICAL,
    4: logging.INFO,
    5: logging.WARNING,
}
_QT_FATAL_VALUE = 3


def _strip_quotes(value: str) -> str:
    """Strip a matching leading/trailing quote pair from *value*."""
    if (value.startswith('"') and value.endswith('"')) or (
        value.startswith("'") and value.endswith("'")
    ):
        return value[1:-1]
    return value


def _load_env_hub(path: str) -> dict[str, str]:
    """Read ``.env.hub`` and return a ``dict`` of key/value pairs.

    Blank lines and ``#`` comments are ignored; surrounding quotes on values
    are stripped. Existing environment variables are never overwritten.
    """
    mapping: dict[str, str] = {}
    if not os.path.isfile(path):
        return mapping
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = _strip_quotes(value).strip()
            # The bundled file originally contained Termux ``$HOME`` paths.
            # Expand them to the current user's home instead of leaving the
            # literal ``$HOME`` string in the environment.
            value = value.replace("${HOME}", str(Path.home()))
            value = value.replace("$HOME", str(Path.home()))
            value = os.path.expandvars(value)
            if key:
                mapping[key] = value
    return mapping


def _find_env_hub() -> str:
    """Prefer the repo file, then the one bundled by PyInstaller."""
    candidates = (Path(ENV_HUB_PATH), bundle_dir() / ".env.hub")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return ENV_HUB_PATH


def _write_error_log(exc_type=None, exc_value=None, exc_traceback=None) -> str:
    """Append an exception traceback to a log file and return its path."""
    path = Path.cwd() / ERROR_LOG_NAME
    if exc_type is not None:
        text = "".join(
            traceback.format_exception(exc_type, exc_value, exc_traceback)
        )
    else:
        text = traceback.format_exc()
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(text)
            handle.write("\n" + "=" * 60 + "\n")
    except OSError:
        return "<unwritable>"
    return str(path)


def _enable_faulthandler(log_path: Path | None = None) -> Path:
    """Turn on faulthandler dumps to *log_path* (default: cwd log file).

    On a hard native crash (abort/segfault) CPython dumps every thread's
    Python stack to this file, which is the only trace a fail-fast crash
    leaves behind. Falls back to stderr if the file cannot be opened, so
    launching with ``python -X faulthandler`` keeps working. Logging only:
    it does not change application behaviour.
    """
    global _FAULTHANDLER_FILE
    path = log_path or (Path.cwd() / FAULTHANDLER_LOG_NAME)
    if _FAULTHANDLER_FILE is not None:  # Re-enabling: release the old file.
        faulthandler.disable()
        try:
            _FAULTHANDLER_FILE.close()
        except OSError:
            pass
        _FAULTHANDLER_FILE = None
    try:
        handle = open(path, "a", encoding="utf-8", buffering=1)
    except OSError:
        faulthandler.enable(all_threads=True)
        return path
    _FAULTHANDLER_FILE = handle
    faulthandler.enable(file=handle, all_threads=True)
    stamp = datetime.now().isoformat(timespec="seconds")
    handle.write(f"\n--- faulthandler enabled {stamp} pid={os.getpid()} ---\n")
    handle.flush()
    return path


def _qt_message_mode_value(mode) -> int:
    """Return the numeric value of a Qt message mode (enum-safe on 6.12)."""
    try:
        return int(getattr(mode, "value", mode))
    except (TypeError, ValueError):
        return 2


def _format_qt_message(mode, context, message: str) -> str:
    """Format one Qt message-handler callback as a log line."""
    value = _qt_message_mode_value(mode)
    name = _QT_MESSAGE_NAMES.get(value, f"QtMessage{value}")
    category = getattr(context, "category", "") or "default"
    location = ""
    source_file = getattr(context, "file", "") or ""
    line = getattr(context, "line", 0) or 0
    if source_file:
        location = f" {source_file}:{line}"
    return f"{name} [{category}]{location}: {message}"


def _qt_message_handler(mode, context, message: str) -> None:
    """Log Qt warnings/critical/fatal messages; never raise.

    Qt's default handler prints these to stderr and aborts on fatal. This
    handler preserves that visibility through the Python logger (and, for
    warning and above, appends one line to the error log) and still aborts
    on fatal, so faulthandler gets a chance to dump the Python stacks.
    """
    value = _qt_message_mode_value(mode)
    try:
        text = _format_qt_message(mode, context, message)
        level = _QT_MESSAGE_LEVELS.get(value, logging.WARNING)
        logger.log(level, "%s", text)
        if level >= logging.WARNING:
            stamp = datetime.now().isoformat(timespec="seconds")
            try:
                with open(Path.cwd() / ERROR_LOG_NAME, "a", encoding="utf-8") as handle:
                    handle.write(f"[{stamp}] {text}\n")
            except OSError:
                pass
    except Exception:  # A message handler must never raise into Qt.
        pass
    if value == _QT_FATAL_VALUE:
        try:
            if _FAULTHANDLER_FILE is not None:
                _FAULTHANDLER_FILE.flush()
        except Exception:
            pass
        os.abort()


class ExitCleaner(QObject):
    """Cleanup signals for graceful exit."""

    cleanup_finished = Signal()


def main() -> None:
    """Application entry point."""
    _enable_faulthandler()
    qInstallMessageHandler(_qt_message_handler)
    env_vars = _load_env_hub(_find_env_hub())
    for key, value in env_vars.items():
        os.environ.setdefault(key, value)

    config = dict(env_vars)
    config.setdefault("APP_NAME", "Talib Video Studio")
    from src import __version__ as _app_version

    config.setdefault("APP_VERSION", _app_version)

    manager = FFmpegManager(config=config)
    status = manager.detect()
    if status.ffmpeg.ok:
        config["FFMPEG_PATH"] = status.ffmpeg.path
        config["FFMPEG_VERSION"] = status.ffmpeg.version
        os.environ.setdefault("FFMPEG_PATH", status.ffmpeg.path)
    if status.ffprobe.ok:
        config["FFPROBE_PATH"] = status.ffprobe.path
        config["FFPROBE_VERSION"] = status.ffprobe.version
        os.environ.setdefault("FFPROBE_PATH", status.ffprobe.path)
    if not status.ok:
        logger.warning("FFmpeg environment is not ready: %s", status.summary())

    try:
        registry = init_effect_registry(config, extra_dir=bundle_dir() / "effects")
    except Exception:
        logger.exception("Effect registry initialization failed; starting empty")
        registry = None

    app = QApplication(sys.argv)
    theme_path = bundle_dir() / "src" / "ui" / "theme.qss"
    if theme_path.is_file():
        sheet = expand(theme_path.read_text(encoding="utf-8"))
        # Arrow glyphs are PNGs (QSS-only arrows win no glyph under a
        # stylesheet); substitute absolute bundle paths for url().
        sheet = sheet.replace(
            "__SPIN_UP__",
            (theme_path.parent / "assets" / "spin_up.png").as_posix(),
        ).replace(
            "__SPIN_DOWN__",
            (theme_path.parent / "assets" / "spin_down.png").as_posix(),
        )
        app.setStyleSheet(sheet)

    icon_path = bundle_dir() / "src" / "ui" / "assets" / "app.ico"
    if icon_path.is_file():
        from PySide6.QtGui import QIcon

        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow(config=config, registry=registry)
    window.setWindowTitle(config["APP_NAME"])

    cleaner = ExitCleaner()
    cleaner.cleanup_finished.connect(app.quit)
    window.cleanup_finished.connect(cleaner.cleanup_finished.emit)

    window.show()

    def handle_top_level_error(exc_type, exc_value, exc_traceback) -> None:
        """Log a fatal error, then shut down cleanly."""
        log_path = _write_error_log(exc_type, exc_value, exc_traceback)
        print(
            f"\n=== ERROR ===\n{exc_type.__name__}: {exc_value}\n"
            f"Details written to: {log_path}\n=====\n"
        )
        cleaner.cleanup_finished.emit()
        app.exit(1)

    sys.excepthook = handle_top_level_error

    try:
        app.exec()
    except Exception as exc:  # pragma: no cover
        handle_top_level_error(type(exc), exc, None)


if __name__ == "__main__":
    main()
