"""Workspace panels for the NLE layout: Effects, Properties and Color.

These panels edit real export settings or real timeline clip data. Effects
that are not implemented are not advertised as available.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QDoubleSpinBox,
    QSlider,
    QFrame,
    QFileDialog,
    QMessageBox,
)

from src.core.grading import is_valid_cube_lut, normalize_grade
from src.ui.panels.base_panel import BasePanel
from src.ui.colors import PALETTE


EFFECT_TARGETS: Dict[str, str] = {
    "Text Overlay": "text",
    "Chroma Key": "chroma",
    "Color Grading": "color",
    "Speed / Time": "properties",
    "Fades & Opacity": "export",
    "Audio Levels": "export",
}


class EffectsPanel(BasePanel):
    """List of effects backed by real controls in the workspace."""

    effect_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        self._targets = dict(EFFECT_TARGETS)
        super().__init__(parent)

    def setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        title = QLabel("Effects")
        title.setObjectName("panel-title")
        layout.addWidget(title)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Filter effects...")
        self._search.textChanged.connect(self._filter)
        layout.addWidget(self._search)

        self._list = QListWidget()
        self._list.addItems(self._targets)
        self._list.itemDoubleClicked.connect(self._activate)
        layout.addWidget(self._list, 1)

        button = QPushButton("Open Selected Effect")
        button.setObjectName("primary-action")
        button.clicked.connect(self._activate)
        layout.addWidget(button)

        note = QLabel(
            "Effects map to working export controls. Third-party plug-ins "
            "are not rendered."
        )
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {PALETTE['text-secondary']}; font-size: 11px;")
        layout.addWidget(note)

    def connect_signals(self) -> None:
        pass

    def set_effects(self, names: Iterable[str]) -> None:
        """Replace the list with supported effect names."""
        self._targets = {
            name: EFFECT_TARGETS.get(name, "export") for name in names
        }
        self._filter(self._search.text())

    def _filter(self, text: str) -> None:
        needle = text.strip().lower()
        self._list.clear()
        for name in self._targets:
            if not needle or needle in name.lower():
                self._list.addItem(name)

    def _activate(self) -> None:
        item = self._list.currentItem()
        if item is not None:
            self.effect_requested.emit(self._targets.get(item.text(), "export"))


class PropertiesPanel(BasePanel):
    """Inspect and edit the selected timeline clip."""

    properties_changed = Signal(dict)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        self._clip_id: Optional[str] = None
        super().__init__(parent)

    def setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)
        title = QLabel("Properties")
        title.setObjectName("panel-title")
        layout.addWidget(title)

        self._name = QLabel("No clip selected")
        self._name.setWordWrap(True)
        layout.addWidget(self._name)

        frame = QFrame()
        frame.setObjectName("panel-container")
        form = QVBoxLayout(frame)
        self._path = QLabel("")
        self._path.setWordWrap(True)
        self._path.setStyleSheet(f"color: {PALETTE['text-secondary']}; font-size: 11px;")
        form.addWidget(self._path)
        self._info = QLabel("")
        self._info.setWordWrap(True)
        form.addWidget(self._info)

        self._speed = QDoubleSpinBox()
        self._speed.setRange(0.25, 4.0)
        self._speed.setSingleStep(0.05)
        self._speed.setValue(1.0)
        form.addWidget(QLabel("Playback speed"))
        form.addWidget(self._speed)

        edge_row = QHBoxLayout()
        self._in_point = QSpinBox()
        self._out_point = QSpinBox()
        for spin in (self._in_point, self._out_point):
            spin.setRange(0, 24 * 60 * 60 * 1000)
            spin.setSuffix(" ms")
        edge_row.addWidget(QLabel("In"))
        edge_row.addWidget(self._in_point, 1)
        edge_row.addWidget(QLabel("Out"))
        edge_row.addWidget(self._out_point, 1)
        form.addLayout(edge_row)
        layout.addWidget(frame)

        apply_btn = QPushButton("Apply to Clip")
        apply_btn.setObjectName("primary-action")
        apply_btn.clicked.connect(self._apply)
        layout.addWidget(apply_btn)
        layout.addStretch(1)

    def connect_signals(self) -> None:
        pass

    def set_clip(self, data: Optional[Dict[str, Any]]) -> None:
        """Populate the panel from clip data (or clear it)."""
        self._clip_id = str(data.get("id")) if data and data.get("id") else None
        if not data:
            self._name.setText("No clip selected")
            self._path.setText("")
            self._info.setText("")
            return
        self._name.setText(str(data.get("name", "Clip")))
        self._path.setText(str(data.get("path", "")))
        start = int(data.get("start", 0))
        duration = int(data.get("duration", 0))
        in_point = int(data.get("in_point_ms", 0))
        out_point = int(data.get("out_point_ms", duration))
        self._in_point.setValue(in_point)
        self._out_point.setValue(max(in_point, out_point))
        self._speed.setValue(float(data.get("speed", 1.0)))
        self._info.setText(
            f"Track {data.get('track_index', 0)}  |  Start {start} ms  |  "
            f"Duration {duration} ms"
        )

    def _apply(self) -> None:
        if self._clip_id is None:
            return
        self.properties_changed.emit(
            {
                "id": self._clip_id,
                "speed": self._speed.value(),
                "in_point_ms": self._in_point.value(),
                "out_point_ms": self._out_point.value(),
            }
        )


class ColorPanel(BasePanel):
    """Color controls that feed the export grade filter chain."""

    grade_changed = Signal(dict)
    lut_path_changed = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)

    def setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)
        title = QLabel("Color")
        title.setObjectName("panel-title")
        layout.addWidget(title)

        self._sliders: Dict[str, Any] = {}
        self._readouts: Dict[str, QLabel] = {}
        specs = (
            ("brightness", -100, 100, 0),
            ("contrast", 0, 200, 100),
            ("saturation", 0, 200, 100),
            ("vibrance", -100, 100, 0),
            ("warmth", -100, 100, 0),
            ("tint", -100, 100, 0),
        )
        for name, low, high, value in specs:
            row = QHBoxLayout()
            slider = QSlider(Qt.Horizontal)
            slider.setRange(low, high)
            slider.setValue(value)
            slider.valueChanged.connect(lambda _v, n=name: self._emit_grade())
            readout = QLabel(f"{value / 100.0:.2f}")
            readout.setFixedWidth(42)
            row.addWidget(QLabel(name.title()), 1)
            row.addWidget(slider, 2)
            row.addWidget(readout)
            layout.addLayout(row)
            self._sliders[name] = slider
            self._readouts[name] = readout

        reset = QPushButton("Reset Color")
        reset.clicked.connect(self.reset)
        layout.addWidget(reset)

        # LUT import (C3): a .cube file applied via ffmpeg lut3d in
        # both preview and export, after the grade sliders above.
        self._lut_path: Optional[str] = None
        layout.addWidget(QLabel("LUT (.cube):"))
        self._lut_label = QLabel("No LUT")
        layout.addWidget(self._lut_label)
        lut_row = QHBoxLayout()
        import_lut = QPushButton("Import LUT...")
        import_lut.clicked.connect(self._import_lut)
        clear_lut = QPushButton("Clear LUT")
        clear_lut.clicked.connect(self._clear_lut)
        lut_row.addWidget(import_lut, 1)
        lut_row.addWidget(clear_lut, 1)
        layout.addLayout(lut_row)
        layout.addStretch(1)

    def connect_signals(self) -> None:
        pass

    def set_grade(self, data: Optional[Dict[str, Any]]) -> None:
        grade = normalize_grade(data)
        for name, slider in self._sliders.items():
            slider.blockSignals(True)
            slider.setValue(int(round(getattr(grade, name) * 100)))
            slider.blockSignals(False)
            self._readouts[name].setText(f"{getattr(grade, name):.2f}")

    def reset(self) -> None:
        self.set_grade({})
        self._emit_grade()
        self._clear_lut()

    def set_lut_path(self, path: Optional[str]) -> None:
        """Show the active LUT without emitting (project restore sync)."""
        self._lut_path = str(path) if path else None
        if self._lut_path:
            name = self._lut_path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
            self._lut_label.setText(name)
        else:
            self._lut_label.setText("No LUT")

    def apply_lut_file(self, path: str) -> bool:
        """Validate and apply a .cube file; emit when accepted."""
        if not is_valid_cube_lut(path):
            return False
        self.set_lut_path(path)
        self.lut_path_changed.emit(str(path))
        return True

    def _import_lut(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "Import LUT (.cube)",
            "",
            "Cube LUT (*.cube);;All files (*)",
        )
        if not path:
            return
        if not self.apply_lut_file(path):
            QMessageBox.warning(
                self,
                "Invalid LUT",
                "This file is not a valid .cube LUT "
                "(missing LUT_3D_SIZE).",
            )

    def _clear_lut(self) -> None:
        self.set_lut_path(None)
        self.lut_path_changed.emit("")

    def _emit_grade(self) -> None:
        raw = {name: slider.value() / 100.0 for name, slider in self._sliders.items()}
        grade = normalize_grade(raw)
        for name, value in grade.to_dict().items():
            self._readouts[name].setText(f"{value:.2f}")
        self.grade_changed.emit(grade.to_dict())
