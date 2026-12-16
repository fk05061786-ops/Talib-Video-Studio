"""FFmpeg discovery, verification and configuration (Qt-free).

Resolution order for each binary: explicit config, environment variable,
persisted settings, bundled ``bin/`` directory (also works inside a
PyInstaller one-folder bundle), then the system ``PATH``. Every candidate is
verified with ``<binary> -version`` before it is reported as usable.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.core.ffmpeg_capabilities import clear_encoder_cache
from src.core.ffmpeg_runner import no_window_creationflags
from src.utils.packaging import resolve_binary, user_data_dir

# Legacy (pre-LOCALAPPDATA) per-user config dir; still read as a fallback so
# a saved FFmpeg path from an older install is not lost on upgrade.
APP_CONFIG_DIR = ".talib-video-studio"
CONFIG_FILENAME = "ffmpeg.json"
_VERSION_RE = re.compile(r"\b(\d+\.\d+(?:\.\d+)?)\b")
_PROBE_TIMEOUT = 15


def legacy_config_path() -> Path:
    """Return the pre-redirect per-user settings file (read fallback only)."""
    return Path.home() / APP_CONFIG_DIR / CONFIG_FILENAME


def default_config_path() -> Path:
    """Return the per-user settings file, independent of install location.

    Lives under ``%LOCALAPPDATA%\\TalibVideoStudio`` so it stays writable
    when the app runs from read-only ``C:\\Program Files``.
    """
    return user_data_dir() / CONFIG_FILENAME


@dataclass
class ProbeResult:
    """Result of probing one executable with ``-version``."""

    path: Optional[str] = None
    version: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.path and self.version and not self.error)

    def describe(self, label: str) -> str:
        if self.ok:
            return f"{label} {self.version} ({self.path})"
        return f"{label}: {self.error or 'not available'}"


@dataclass
class FFmpegStatus:
    """Combined availability of ffmpeg and ffprobe."""

    ffmpeg: ProbeResult = field(default_factory=ProbeResult)
    ffprobe: ProbeResult = field(default_factory=ProbeResult)
    errors: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.ffmpeg.ok and self.ffprobe.ok and not self.errors

    def summary(self) -> str:
        parts = [
            self.ffmpeg.describe("ffmpeg"),
            self.ffprobe.describe("ffprobe"),
        ]
        if self.errors:
            parts.extend(self.errors)
        return "; ".join(parts)


def probe_binary(path: str | Path, timeout: int = _PROBE_TIMEOUT) -> ProbeResult:
    """Run ``<path> -version`` safely and extract the version string."""
    binary = str(path)
    if not binary:
        return ProbeResult(error="No executable path given")
    try:
        result = subprocess.run(
            [binary, "-version"],
            capture_output=True,
            text=True,
            timeout=max(1, int(timeout)),
            check=False,
            creationflags=no_window_creationflags(),
        )
    except FileNotFoundError:
        return ProbeResult(path=binary, error=f"executable not found: '{binary}'")
    except subprocess.TimeoutExpired:
        return ProbeResult(path=binary, error=f"'{binary}' did not respond to -version")
    except OSError as exc:
        return ProbeResult(path=binary, error=f"cannot execute '{binary}': {exc}")
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        message = detail[0] if detail else f"exit code {result.returncode}"
        return ProbeResult(path=binary, error=f"'{binary}' -version failed: {message}")
    match = _VERSION_RE.search(result.stdout or "")
    if match is None:
        return ProbeResult(path=binary, error=f"'{binary}' returned no version")
    return ProbeResult(path=binary, version=match.group(1))


class FFmpegManager:
    """Find, verify and persist the FFmpeg executables used for export."""

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        base_dir: Optional[str | Path] = None,
        path_env: Optional[str] = None,
        config_file: Optional[str | Path] = None,
    ) -> None:
        self.base_dir = Path(base_dir) if base_dir else None
        self.path_env = path_env
        self.config_file = (
            Path(config_file) if config_file else default_config_path()
        )
        saved = self.load_config()
        self._config: Dict[str, Any] = dict(saved)
        for key, value in (config or {}).items():
            if value:
                self._config[key] = value

    # ------------------------------------------------------------------
    # Persisted configuration
    # ------------------------------------------------------------------

    def load_config(self) -> Dict[str, str]:
        """Read saved paths; malformed or missing files yield an empty dict."""
        try:
            data = json.loads(self.config_file.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            # Upgrade fallback: read the legacy home-based file when using
            # the default (LOCALAPPDATA) location and it does not exist yet.
            # Writes never go to the legacy location.
            try:
                is_default = self.config_file == default_config_path()
            except Exception:
                is_default = False
            if not is_default:
                return {}
            try:
                data = json.loads(legacy_config_path().read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                return {}
        if not isinstance(data, dict):
            return {}
        return {
            key: str(data[key])
            for key in ("FFMPEG_PATH", "FFPROBE_PATH")
            if data.get(key)
        }

    def save_config(
        self,
        ffmpeg_path: Optional[str | Path] = None,
        ffprobe_path: Optional[str | Path] = None,
    ) -> None:
        """Persist configured executable paths to the user settings file."""
        if ffmpeg_path:
            self._config["FFMPEG_PATH"] = str(ffmpeg_path)
        if ffprobe_path:
            self._config["FFPROBE_PATH"] = str(ffprobe_path)
        self.config_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            key: self._config[key]
            for key in ("FFMPEG_PATH", "FFPROBE_PATH")
            if self._config.get(key)
        }
        self.config_file.write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )

    def configured_paths(self) -> Tuple[Optional[str], Optional[str]]:
        return (
            self._config.get("FFMPEG_PATH"),
            self._config.get("FFPROBE_PATH"),
        )

    def as_config(self) -> Dict[str, str]:
        """Return config entries suitable for ``MainWindow(config=...)``."""
        return {
            key: str(self._config[key])
            for key in ("FFMPEG_PATH", "FFPROBE_PATH")
            if self._config.get(key)
        }

    # ------------------------------------------------------------------
    # Discovery and verification
    # ------------------------------------------------------------------

    def resolve(self, kind: str) -> Optional[str]:
        """Resolve ``ffmpeg`` or ``ffprobe`` via config, bundle or PATH."""
        return resolve_binary(
            kind,
            self._config,
            base_dir=self.base_dir,
            path_env=self.path_env,
        )

    def detect(self) -> FFmpegStatus:
        """Resolve and verify both configured executables."""
        return self.probe_candidates()

    def probe_candidates(
        self,
        ffmpeg_path: Optional[str | Path] = None,
        ffprobe_path: Optional[str | Path] = None,
    ) -> FFmpegStatus:
        """Verify candidate paths without changing saved or current config."""
        errors: List[str] = []
        results: Dict[str, ProbeResult] = {}
        candidates = (
            ("ffmpeg", ffmpeg_path),
            ("ffprobe", ffprobe_path),
        )
        for kind, candidate in candidates:
            path = str(candidate) if candidate else self.resolve(kind)
            if path is None:
                label = "FFmpeg" if kind == "ffmpeg" else "FFprobe"
                errors.append(
                    f"{label} not found. Set {kind.upper()}_PATH in "
                    "Settings / Configure FFmpeg, add it to PATH, or place "
                    f"{kind}{'.exe' if os.name == 'nt' else ''} in the app's bin/ folder."
                )
                results[kind] = ProbeResult(
                    error=f"{kind} not found on config, bundle or PATH"
                )
            else:
                results[kind] = probe_binary(path)
                if not results[kind].ok:
                    errors.append(results[kind].error)
        return FFmpegStatus(
            ffmpeg=results["ffmpeg"], ffprobe=results["ffprobe"], errors=errors
        )

    def validate(self) -> Optional[str]:
        """Return a clear error when the export environment is not usable."""
        status = self.detect()
        if status.ok:
            return None
        return " ".join(status.errors) or "FFmpeg verification failed."

    def ffmpeg_path(self) -> Optional[str]:
        """Return a verified ffmpeg path, or ``None``."""
        status = self.detect()
        return status.ffmpeg.path if status.ffmpeg.ok else None

    def status_text(self) -> str:
        return self.detect().summary()

    def configure(
        self,
        ffmpeg_path: Optional[str | Path] = None,
        ffprobe_path: Optional[str | Path] = None,
        persist: bool = True,
    ) -> FFmpegStatus:
        """Set paths, optionally persist them, and re-verify."""
        if persist:
            self.save_config(ffmpeg_path, ffprobe_path)
        else:
            if ffmpeg_path:
                self._config["FFMPEG_PATH"] = str(ffmpeg_path)
            if ffprobe_path:
                self._config["FFPROBE_PATH"] = str(ffprobe_path)
        # FFmpeg path changed; cached encoder results are no longer valid.
        clear_encoder_cache()
        return self.detect()
