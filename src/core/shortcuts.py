"""Qt-free keyboard shortcut mapping and dispatch helpers.

The UI layer converts Qt key events into canonical strings; resolution and
dispatch stay here so they can be unit-tested without PySide6 or a display.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, Iterable, Optional


@dataclass(frozen=True)
class ShortcutAction:
    """A single key-to-action binding."""

    key: str
    action_id: str
    description: str
    context: str = "nle"


SHORTCUTS: tuple[ShortcutAction, ...] = (
    ShortcutAction("Space", "play_pause", "Play / pause the monitor"),
    ShortcutAction("J", "shuttle_reverse", "Shuttle reverse (repeat for faster)"),
    ShortcutAction("K", "shuttle_pause", "Shuttle stop / pause"),
    ShortcutAction("L", "shuttle_forward", "Shuttle forward (repeat for faster)"),
    ShortcutAction("Left", "previous_frame", "Step one frame backward"),
    ShortcutAction("Right", "next_frame", "Step one frame forward"),
    ShortcutAction("I", "set_in", "Set In point"),
    ShortcutAction("O", "set_out", "Set Out point"),
    ShortcutAction("U", "clear_trim", "Clear In/Out points"),
    ShortcutAction("S", "split", "Split / razor clip at playhead"),
    ShortcutAction("Shift+R", "roll_edit", "Roll edit at selected boundary"),
    ShortcutAction("Shift+S", "slip_edit", "Slip selected clip source"),
    ShortcutAction("Shift+L", "slide_edit", "Slide selected clip"),
    ShortcutAction("Ctrl+D", "duplicate", "Duplicate selected clips"),
    ShortcutAction("Delete", "delete", "Delete selected clip"),
    ShortcutAction("Shift+Delete", "ripple_delete", "Ripple delete selected clip"),
    ShortcutAction("V", "select_tool", "Select tool"),
    ShortcutAction("C", "razor_tool", "Razor tool"),
    ShortcutAction("B", "razor_tool", "Razor tool"),
    ShortcutAction("Ctrl+=", "zoom_in", "Zoom timeline in"),
    ShortcutAction("Plus", "zoom_in", "Zoom timeline in"),
    ShortcutAction("Ctrl+-", "zoom_out", "Zoom timeline out"),
    ShortcutAction("Minus", "zoom_out", "Zoom timeline out"),
    ShortcutAction("Ctrl+0", "zoom_fit", "Fit timeline to view"),
    ShortcutAction("Home", "go_start", "Go to sequence start"),
    ShortcutAction("End", "go_end", "Go to sequence end"),
    ShortcutAction("Ctrl+A", "select_all", "Select all clips"),
    ShortcutAction("Ctrl+Z", "undo", "Undo the last edit"),
    ShortcutAction("Ctrl+Shift+Z", "redo", "Redo the last undone edit"),
    ShortcutAction("Ctrl+Y", "redo", "Redo the last undone edit"),
    ShortcutAction("Ctrl+C", "copy", "Copy selected clips"),
    ShortcutAction("Ctrl+V", "paste", "Paste copied clips"),
    ShortcutAction("M", "add_marker", "Add marker at playhead"),
    ShortcutAction("Shift+M", "next_marker", "Go to next marker"),
    ShortcutAction("Ctrl+M", "previous_marker", "Go to previous marker"),
    ShortcutAction("N", "toggle_snap", "Toggle snapping"),
    ShortcutAction("Shift+H", "toggle_track_visibility", "Toggle track visibility"),
)

_MODIFIER_ALIASES = {
    "control": "Ctrl",
    "ctrl": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "meta": "Meta",
    "command": "Meta",
}
_MODIFIER_ORDER = ("Ctrl", "Alt", "Shift", "Meta")
_KEY_ALIASES = {
    "space": "Space",
    "left": "Left",
    "right": "Right",
    "up": "Up",
    "down": "Down",
    "delete": "Delete",
    "del": "Delete",
    "escape": "Esc",
    "esc": "Esc",
    "return": "Enter",
    "enter": "Enter",
}


def normalize_shortcut(sequence: str) -> str:
    """Return a canonical shortcut string (``Ctrl+Shift+S`` style)."""
    raw = str(sequence).strip()
    if raw in ("+", "plus"):
        return "Plus"
    if raw in ("-", "minus"):
        return "Minus"
    pieces = [piece.strip() for piece in raw.split("+") if piece.strip()]
    if not pieces:
        return ""
    modifiers = []
    keys = []
    for piece in pieces:
        canonical = _MODIFIER_ALIASES.get(piece.lower())
        if canonical:
            if canonical not in modifiers:
                modifiers.append(canonical)
        else:
            keys.append(piece)
    modifiers.sort(key=lambda item: _MODIFIER_ORDER.index(item))
    if not keys:
        return "+".join(modifiers)
    key = keys[-1]
    if len(key) == 1 and key.isalpha():
        key = key.upper()
    else:
        key = _KEY_ALIASES.get(key.lower(), key)
    return "+".join(modifiers + [key])


def resolve_shortcut(
    sequence: str,
    context: Optional[str] = "nle",
    bindings: Iterable[ShortcutAction] = SHORTCUTS,
) -> Optional[ShortcutAction]:
    """Resolve a key sequence, preferring the requested context."""
    key = normalize_shortcut(sequence)
    available = tuple(bindings)
    if context is not None:
        scoped = [item for item in available if item.context == context and item.key == key]
        if scoped:
            return scoped[0]
    return next((item for item in available if item.key == key), None)


def is_text_input_class(class_name: str) -> bool:
    """Return whether a Qt widget class receives ordinary text input."""
    name = class_name.lower()
    ignored = (
        "qlineedit",
        "qtextedit",
        "qplaintextedit",
        "qspinbox",
        "qdoublespinbox",
        "qcombobox",
        "qkeysequenceedit",
    )
    return any(token in name for token in ignored)


def dispatch_shortcut(
    action: ShortcutAction, handlers: Dict[str, Callable[[], object]]
) -> bool:
    """Invoke the handler registered for *action*, returning success."""
    handler = handlers.get(action.action_id)
    if handler is None:
        return False
    handler()
    return True
