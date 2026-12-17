"""Per-user UI preferences persisted as JSON in the user data dir.

The file lives next to the logs/cache under
``%LOCALAPPDATA%\\TalibVideoStudio`` (see :mod:`src.utils.packaging`), so
the app can persist choices such as the theme even when installed into a
read-only location. Missing, unreadable, or malformed files fall back to
defaults instead of raising.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from src.utils.packaging import user_data_dir

PREFERENCES_FILENAME = "ui_preferences.json"
THEME_KEY = "theme"
DEFAULT_THEME = "dark"


def preferences_path() -> Path:
    """Return the JSON preferences file location."""
    return user_data_dir() / PREFERENCES_FILENAME


def load_preferences(path: Optional[Path] = None) -> Dict[str, Any]:
    """Read the preferences mapping (empty dict on any failure)."""
    target = Path(path) if path is not None else preferences_path()
    try:
        with open(target, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_preferences(
    preferences: Dict[str, Any], path: Optional[Path] = None
) -> bool:
    """Write *preferences* as JSON; return ``False`` on I/O failure."""
    target = Path(path) if path is not None else preferences_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8") as handle:
            json.dump(preferences, handle, indent=2)
    except OSError:
        return False
    return True


def load_theme(default: str = DEFAULT_THEME) -> str:
    """Return the persisted theme name, or *default* if unavailable."""
    from src.ui.colors import THEMES

    value = load_preferences().get(THEME_KEY, default)
    return value if value in THEMES else default


def save_theme(theme: str) -> bool:
    """Persist *theme* (keeping other preferences); ``False`` if invalid."""
    from src.ui.colors import THEMES

    if theme not in THEMES:
        return False
    preferences = load_preferences()
    preferences[THEME_KEY] = theme
    return save_preferences(preferences)
