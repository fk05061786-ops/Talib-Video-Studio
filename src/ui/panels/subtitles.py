"""Captions / Subtitles panel for Talib Video Studio.

Lets the user import ``.srt`` files and add/edit/delete timed caption
cues (start/end, text, font size, color, vertical position). Cues are
plain dicts (see ``src.core.subtitles.normalize_cue_dict``) held by the
timeline panel, persisted in the ``.tvs`` project file, and burned into
both the preview and the FFmpeg export. Every mutation emits
``cues_changed`` exactly once; the main window forwards it to the
timeline (one undo entry) and guards the reverse sync.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.core.subtitles import (
    CUE_COLORS,
    CUE_POSITIONS,
    cue_to_dict,
    format_srt_time,
    normalize_cue_dict,
    normalize_cues,
    parse_srt,
)
from src.ui.panels.base_panel import BasePanel


class CaptionsPanel(BasePanel):
    """Caption cue list + editor (import .srt, add/edit/delete cues)."""

    cues_changed = Signal(list)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        self._cues: List[Dict[str, Any]] = []
        self._playhead_ms = 0
        self._syncing = False
        super().__init__(parent)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        button_row = QHBoxLayout()
        self._import_btn = QPushButton("Import .srt")
        self._import_btn.setObjectName("captions-import-btn")
        self._add_btn = QPushButton("Add Cue at Playhead")
        self._add_btn.setObjectName("captions-add-btn")
        self._playhead_label = QLabel("Playhead: 00:00:00,000")
        self._playhead_label.setObjectName("captions-playhead-label")
        button_row.addWidget(self._import_btn)
        button_row.addWidget(self._add_btn)
        button_row.addStretch(1)
        layout.addLayout(button_row)

        # Playhead readout on its own row so the button row stays narrow
        # enough for a compact dock.
        playhead_row = QHBoxLayout()
        playhead_row.addWidget(self._playhead_label)
        playhead_row.addStretch(1)
        layout.addLayout(playhead_row)

        self._list = QListWidget()
        self._list.setObjectName("captions-list")
        layout.addWidget(self._list, 1)

        editor = QVBoxLayout()
        time_row = QHBoxLayout()
        self._start_spin = QSpinBox()
        self._start_spin.setObjectName("captions-start-spin")
        self._start_spin.setRange(0, 86_400_000)
        self._start_spin.setSuffix(" ms")
        self._end_spin = QSpinBox()
        self._end_spin.setObjectName("captions-end-spin")
        self._end_spin.setRange(0, 86_400_000)
        self._end_spin.setSuffix(" ms")
        # Cap the wide range spins so Start/End fit one compact row.
        self._start_spin.setMaximumWidth(120)
        self._end_spin.setMaximumWidth(120)
        time_row.addWidget(QLabel("Start"))
        time_row.addWidget(self._start_spin)
        time_row.addWidget(QLabel("End"))
        time_row.addWidget(self._end_spin)
        time_row.addStretch(1)
        editor.addLayout(time_row)

        from PySide6.QtWidgets import QLineEdit

        self._text_edit = QLineEdit()
        self._text_edit.setObjectName("captions-text-edit")
        self._text_edit.setPlaceholderText("Caption text")
        editor.addWidget(self._text_edit)

        style_row = QHBoxLayout()
        self._font_spin = QSpinBox()
        self._font_spin.setObjectName("captions-font-spin")
        self._font_spin.setRange(8, 200)
        self._font_spin.setValue(48)
        self._color_combo = QComboBox()
        self._color_combo.setObjectName("captions-color-combo")
        self._color_combo.addItems(list(CUE_COLORS))
        self._position_combo = QComboBox()
        self._position_combo.setObjectName("captions-position-combo")
        self._position_combo.addItems(list(CUE_POSITIONS))
        style_row.addWidget(QLabel("Font"))
        style_row.addWidget(self._font_spin)
        style_row.addWidget(QLabel("Color"))
        style_row.addWidget(self._color_combo)
        style_row.addStretch(1)
        editor.addLayout(style_row)

        position_row = QHBoxLayout()
        position_row.addWidget(QLabel("Position"))
        position_row.addWidget(self._position_combo)
        position_row.addStretch(1)
        editor.addLayout(position_row)

        action_row = QHBoxLayout()
        self._update_btn = QPushButton("Update Selected")
        self._update_btn.setObjectName("captions-update-btn")
        self._delete_btn = QPushButton("Delete Selected")
        self._delete_btn.setObjectName("captions-delete-btn")
        action_row.addWidget(self._update_btn)
        action_row.addWidget(self._delete_btn)
        action_row.addStretch(1)
        editor.addLayout(action_row)

        self._status_label = QLabel("")
        self._status_label.setObjectName("captions-status-label")
        editor.addWidget(self._status_label)
        layout.addLayout(editor)

    def connect_signals(self) -> None:
        self._import_btn.clicked.connect(self._on_import_clicked)
        self._add_btn.clicked.connect(self.add_cue_at_playhead)
        self._update_btn.clicked.connect(self.update_selected_cue)
        self._delete_btn.clicked.connect(self.delete_selected_cue)
        self._list.currentRowChanged.connect(self._load_editors)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def set_cues(self, cues) -> None:
        """Replace the cue list from outside (timeline sync / undo)."""
        self._syncing = True
        try:
            self._cues = normalize_cues(cues)
            self._refresh_list()
        finally:
            self._syncing = False

    def get_cues(self) -> List[Dict[str, Any]]:
        return copy.deepcopy(self._cues)

    def set_playhead_ms(self, position_ms: int) -> None:
        self._playhead_ms = max(0, int(position_ms or 0))
        self._playhead_label.setText(
            "Playhead: " + format_srt_time(self._playhead_ms)
        )

    def import_srt_file(self, path) -> int:
        """Import an .srt file, merging cues; returns imported count."""
        text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
        imported = [cue_to_dict(cue) for cue in parse_srt(text)]
        if imported:
            self._cues = normalize_cues([*self._cues, *imported])
            self._refresh_list()
            self._emit()
        self._set_status(f"Imported {len(imported)} cue(s).")
        return len(imported)

    def add_cue_at_playhead(self) -> bool:
        cue = normalize_cue_dict(
            {
                "start_ms": self._playhead_ms,
                "end_ms": self._playhead_ms + 2000,
                "text": "Caption",
                "style": {
                    "font_size": self._font_spin.value(),
                    "color": self._color_combo.currentText() or "white",
                    "position": self._position_combo.currentText() or "bottom",
                },
            }
        )
        if cue is None:
            return False
        self._cues = normalize_cues([*self._cues, cue])
        self._refresh_list()
        for row, item in enumerate(self._cues):
            if item == cue:
                self._list.setCurrentRow(row)
                break
        self._emit()
        return True

    def update_selected_cue(self) -> bool:
        index = self._selected_index()
        if index is None:
            return False
        cue = self._read_editors()
        if cue is None:
            self._set_status("Invalid cue times or empty text.")
            return False
        self._cues[index] = cue
        self._cues = normalize_cues(self._cues)
        self._refresh_list()
        self._emit()
        return True

    def delete_selected_cue(self) -> bool:
        index = self._selected_index()
        if index is None:
            return False
        del self._cues[index]
        self._refresh_list()
        self._emit()
        return True

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _emit(self) -> None:
        if not self._syncing:
            self.cues_changed.emit(copy.deepcopy(self._cues))

    def _set_status(self, message: str) -> None:
        self._status_label.setText(message)

    def _selected_index(self) -> Optional[int]:
        row = self._list.currentRow()
        return row if 0 <= row < len(self._cues) else None

    def _refresh_list(self) -> None:
        row = self._list.currentRow()
        self._list.blockSignals(True)
        try:
            self._list.clear()
            for cue in self._cues:
                label = (
                    f"{format_srt_time(int(cue['start_ms']))} - "
                    f"{format_srt_time(int(cue['end_ms']))}  "
                    f"{str(cue.get('text', '')).replace(chr(10), ' ')[:48]}"
                )
                self._list.addItem(QListWidgetItem(label))
        finally:
            self._list.blockSignals(False)
        if 0 <= row < len(self._cues):
            self._list.setCurrentRow(row)

    def _load_editors(self, row: int) -> None:
        if not 0 <= row < len(self._cues):
            return
        cue = self._cues[row]
        style = cue.get("style") or {}
        self._start_spin.blockSignals(True)
        self._end_spin.blockSignals(True)
        self._start_spin.setValue(int(cue.get("start_ms", 0)))
        self._end_spin.setValue(int(cue.get("end_ms", 0)))
        self._start_spin.blockSignals(False)
        self._end_spin.blockSignals(False)
        self._text_edit.setText(str(cue.get("text", "")).replace("\n", " "))
        self._font_spin.setValue(int(style.get("font_size", 48) or 48))
        color_index = self._color_combo.findText(str(style.get("color", "white")))
        if color_index >= 0:
            self._color_combo.setCurrentIndex(color_index)
        pos_index = self._position_combo.findText(
            str(style.get("position", "bottom"))
        )
        if pos_index >= 0:
            self._position_combo.setCurrentIndex(pos_index)

    def _read_editors(self) -> Optional[Dict[str, Any]]:
        return normalize_cue_dict(
            {
                "start_ms": self._start_spin.value(),
                "end_ms": self._end_spin.value(),
                "text": self._text_edit.text(),
                "style": {
                    "font_size": self._font_spin.value(),
                    "color": self._color_combo.currentText() or "white",
                    "position": self._position_combo.currentText() or "bottom",
                },
            }
        )

    def _on_import_clicked(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, "Import Subtitles", "", "Subtitle files (*.srt)"
        )
        if not path:
            return
        try:
            self.import_srt_file(path)
        except OSError as exc:
            self._set_status(f"Import failed: {exc}")
