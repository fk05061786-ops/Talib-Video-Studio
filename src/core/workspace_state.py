"""Qt-free helpers for persisting the editor workspace layout.

The main window owns the real Qt widgets; this module only validates and
encodes the layout payload so the logic can be unit-tested without PySide6.
"""

from __future__ import annotations

import base64
from typing import Any, Dict, List, Optional


def encode_dock_state(raw: bytes) -> str:
    """Encode a Qt ``saveState()`` payload as base64 text."""
    return base64.b64encode(bytes(raw)).decode("ascii")


def decode_dock_state(value: str) -> Optional[bytes]:
    """Decode a base64 dock payload, returning ``None`` when malformed."""
    if not value:
        return None
    try:
        return base64.b64decode(str(value), validate=True)
    except Exception:
        return None


def normalize_workspace(state: Any) -> Dict[str, Any]:
    """Return only the well-formed parts of a workspace payload."""
    if not isinstance(state, dict):
        return {}
    result: Dict[str, Any] = {}
    docks = state.get("docks")
    if isinstance(docks, str) and docks and decode_dock_state(docks) is not None:
        result["docks"] = docks
    splitter = state.get("splitter")
    if isinstance(splitter, (list, tuple)) and len(splitter) == 2:
        try:
            result["splitter"] = [max(0, int(value)) for value in splitter]
        except (TypeError, ValueError):
            pass
    panels = state.get("panels")
    if isinstance(panels, dict):
        result["panels"] = {
            str(name): bool(visible) for name, visible in panels.items()
        }
    # Phase 2 (D6): active named workspace, tolerant read (key optional).
    workspace = state.get("workspace")
    if isinstance(workspace, str) and workspace in {
        "editing",
        "color",
        "effects",
        "audio",
        "export",
    }:
        result["workspace"] = workspace
    return result
