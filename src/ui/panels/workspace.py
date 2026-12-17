"""Workspace panels for the NLE layout: Effects, Effect Controls and Color.

These panels edit real export settings or real timeline clip data. Effects
that are not implemented are not advertised as available.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, Iterable, Optional

from PySide6.QtCore import QEvent, QRect, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPalette
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QLabel,
    QListWidget,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QDoubleSpinBox,
    QSlider,
    QFrame,
    QScrollArea,
    QCheckBox,
    QComboBox,
    QToolButton,
    QSizePolicy,
    QFileDialog,
    QMessageBox,
)

from src.core.chroma import normalize_chroma
from src.core.grading import is_valid_cube_lut, normalize_grade
from src.core.integration import keyframes_from_data, keyframes_to_data
from src.core.keyframes import KeyframeTrack
from src.core.text_styles import POSITIONS, TextStyle, style_from_dict
from src.core.transitions import TRANSITION_PRESETS, xfade_type_for
from src.ui.panels.base_panel import BasePanel


EFFECT_TARGETS: Dict[str, str] = {
    "Text Overlay": "text",
    "Chroma Key": "chroma",
    "Color Grading": "color",
    "Speed / Time": "properties",
    "Fades & Opacity": "export",
    "Audio Levels": "export",
    "Audio Enhancement": "export",
}


class EffectsPanel(BasePanel):
    """List of effects backed by real controls in the workspace."""

    effect_requested = Signal(str)
    # Phase W2: (xfade kind or None for clear, duration_ms)
    transition_apply_requested = Signal(str, int)
    transition_clear_requested = Signal()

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
        note.setObjectName("muted-label")
        note.setWordWrap(True)
        layout.addWidget(note)

        # Phase W2 transitions: preset + duration for the junction at the
        # selected clip (applied by MainWindow to the timeline pair).
        transitions_title = QLabel("Transitions")
        transitions_title.setObjectName("panel-title")
        layout.addWidget(transitions_title)

        self._transition_preset = QComboBox()
        self._transition_preset.setObjectName("transition-preset-combo")
        for label, _kind in TRANSITION_PRESETS:
            self._transition_preset.addItem(label)
        self._transition_preset.setToolTip(
            "Cinematic transition at the selected clip's junction "
            "(export and preview use FFmpeg xfade)."
        )
        layout.addWidget(self._transition_preset)

        self._transition_duration = QSpinBox()
        self._transition_duration.setObjectName("transition-duration-spin")
        self._transition_duration.setRange(200, 3000)
        self._transition_duration.setValue(500)
        self._transition_duration.setSuffix(" ms")
        self._transition_duration.setToolTip("Transition duration")
        layout.addWidget(self._transition_duration)

        hint = QLabel(
            "Applies between the selected clip and its neighbour on the "
            "same track."
        )
        hint.setObjectName("muted-label")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        transition_row = QHBoxLayout()
        self._transition_apply_btn = QPushButton("Apply Transition")
        self._transition_apply_btn.setObjectName("transition-apply-btn")
        self._transition_apply_btn.clicked.connect(
            self._on_transition_apply_clicked
        )
        transition_row.addWidget(self._transition_apply_btn)
        self._transition_clear_btn = QPushButton("Clear Transition")
        self._transition_clear_btn.setObjectName("transition-clear-btn")
        self._transition_clear_btn.clicked.connect(
            self._on_transition_clear_clicked
        )
        transition_row.addWidget(self._transition_clear_btn)
        layout.addLayout(transition_row)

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

    def transition_settings(self):
        """Return ``(kind_or_None, duration_ms)`` from the W2 controls."""
        index = self._transition_preset.currentIndex()
        _label, kind = TRANSITION_PRESETS[index]
        return kind, int(self._transition_duration.value())

    def set_transition_settings(self, kind, duration_ms=None) -> None:
        """Reflect a stored transition in the preset/duration controls."""
        target = xfade_type_for(kind) if kind else None
        index = 0
        for position, (_label, preset_kind) in enumerate(TRANSITION_PRESETS):
            if preset_kind is not None and preset_kind == target:
                index = position
                break
        self._transition_preset.setCurrentIndex(index)
        if duration_ms is not None:
            self._transition_duration.setValue(int(duration_ms))

    def _on_transition_apply_clicked(self) -> None:
        kind, duration_ms = self.transition_settings()
        self.transition_apply_requested.emit(kind or "", duration_ms)

    def _on_transition_clear_clicked(self) -> None:
        self.transition_clear_requested.emit()


_GRADE_SPECS = (
    ("brightness", -100, 100, 0),
    ("contrast", 0, 200, 100),
    ("saturation", 0, 200, 100),
    ("vibrance", -100, 100, 0),
    ("warmth", -100, 100, 0),
    ("tint", -100, 100, 0),
)


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


class _WrappingCheckBox(QCheckBox):
    """Checkbox whose text wraps instead of being clipped.

    The full text stays on the widget (``text()`` and the tooltip keep
    it); only the painting wraps it when a narrow dock squeezes the
    widget. The height is negotiated through ``heightForWidth`` so the
    layout reserves room for every line.
    """

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        policy = QSizePolicy(QSizePolicy.Ignored, QSizePolicy.Minimum)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def _contents_rect(self) -> QRect:
        option = QStyleOptionButton()
        self.initStyleOption(option)
        return self.style().subElementRect(
            QStyle.SE_CheckBoxContents, option, self
        )

    def _text_height(self, width: int) -> int:
        available = max(1, width - self._contents_rect().left() - 2)
        metrics = QFontMetrics(self.font())
        wrapped = metrics.boundingRect(
            QRect(0, 0, available, 10000), Qt.TextWordWrap, self.text()
        )
        return max(metrics.height(), wrapped.height())

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._text_height(width) + 6

    def resizeEvent(self, event) -> None:
        # The enclosing scroll widget sizes itself from sizeHint(), which
        # does not run height-for-width, so reserve the wrapped height
        # explicitly for the width we actually got.
        super().resizeEvent(event)
        required = self.heightForWidth(self.width())
        if self.minimumHeight() != required:
            self.setMinimumHeight(required)

    def paintEvent(self, event) -> None:
        option = QStyleOptionButton()
        self.initStyleOption(option)
        contents = self.style().subElementRect(
            QStyle.SE_CheckBoxContents, option, self
        )
        text = option.text
        option.text = ""
        painter = QStylePainter(self)
        painter.drawControl(QStyle.CE_CheckBox, option)
        if text:
            painter.setPen(self.palette().color(QPalette.WindowText))
            painter.drawText(
                contents,
                Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap,
                text,
            )
        painter.end()


class EffectControlsPanel(BasePanel):
    """Per-clip effect controls wired to real render/clip state.

    Each group edits the same clip-dict keys the sequence renderer
    and preview consume (``text_style``, ``chroma``, ``grade``,
    ``opacity``, ``fade_in_ms``/``fade_out_ms``, flat ``volume``,
    ``scale``/``pos_x``/``pos_y``/``rotation``),
    so every control here changes actual output. Edits are emitted
    on Apply as one ``properties_changed`` dict; the timeline
    persists them through a single undoable commit. A group that
    is toggled off emits its neutral value (no text, no grade,
    chroma disabled, full opacity, unity volume).
    """

    properties_changed = Signal(dict)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        self._clip_id: Optional[str] = None
        self._keyframes: Dict[str, Any] = {}
        self._playhead_ms = 0
        self._clip_start_ms = 0
        self._clip_duration_ms = 0
        self._kf_buttons: Dict[str, QToolButton] = {}
        self._text_drafts: Dict[str, str] = {}
        self._base_text: Dict[str, Any] = TextStyle().to_dict()
        super().__init__(parent)

    def _group(self, form: QVBoxLayout, key: str, title: str):
        frame = QFrame()
        frame.setObjectName("effect-group")
        box = QVBoxLayout(frame)
        box.setContentsMargins(6, 6, 6, 6)
        box.setSpacing(4)
        toggle = QCheckBox(title)
        toggle.setObjectName(f"fx-{key}")
        toggle.setProperty("fxToggle", True)
        box.addWidget(toggle)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(3)
        box.addWidget(body)
        toggle.toggled.connect(body.setEnabled)
        body.setEnabled(False)
        form.addWidget(frame)
        return toggle, body_layout

    @staticmethod
    def _slider_row(parent_layout, label, low, high, value=0, stopwatch_btn=None):
        row = QHBoxLayout()
        slider = QSlider(Qt.Horizontal)
        slider.setRange(low, high)
        slider.setValue(value)
        readout = QLabel(str(value))
        readout.setFixedWidth(42)
        row.addWidget(QLabel(label), 1)
        row.addWidget(slider, 2)
        row.addWidget(readout)
        if stopwatch_btn is not None:
            row.addWidget(stopwatch_btn)
        parent_layout.addLayout(row)
        return slider, readout

    def _stopwatch(self, param: str, object_name: str) -> QToolButton:
        button = QToolButton()
        button.setObjectName(object_name)
        button.setText("⏱")
        button.setCheckable(True)
        button.setFixedWidth(28)
        button.setToolTip(
            f"Add/remove {param} keyframe at the playhead"
        )
        button.clicked.connect(lambda _checked=False, p=param: self._on_stopwatch(p))
        self._kf_buttons[param] = button
        return button

    def setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)
        title = QLabel("Effect Controls")
        title.setObjectName("panel-title")
        layout.addWidget(title)

        self._name = QLabel("No clip selected")
        self._name.setWordWrap(True)
        layout.addWidget(self._name)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        # The other effect groups can force the scroll content wider than
        # the dock; track the viewport so the speed controls stay visible.
        self._scroll = scroll
        scroll.viewport().installEventFilter(self)
        body = QWidget()
        form = QVBoxLayout(body)
        form.setContentsMargins(6, 8, 6, 6)
        form.setSpacing(6)

        frame = QFrame()
        frame.setObjectName("panel-container")
        form_layout = QVBoxLayout(frame)
        self._path = QLabel("")
        self._path.setObjectName("muted-label")
        self._path.setWordWrap(True)
        form_layout.addWidget(self._path)
        self._info = QLabel("")
        self._info.setWordWrap(True)
        form_layout.addWidget(self._info)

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
        form_layout.addLayout(edge_row)
        form.addWidget(frame)

        # Speed / Duration (Phase W1): per-clip speed multiplier plus
        # export-only smooth slow-motion. Non-unity speed auto-checks
        # the group so the spinbox alone (existing tests / callers)
        # is enough to take effect on Apply.
        self._speed_toggle, speed_box = self._group(
            form, "speed", "Speed / Duration"
        )
        # Speed is a core clip property: keep its body enabled at all
        # times (a disabled spinbox cannot take keyboard focus, which
        # would break MainWindow shortcut filtering). Unchecking the
        # group still resets speed on Apply.
        _speed_body = speed_box.parent()
        if _speed_body is not None:
            try:
                self._speed_toggle.toggled.disconnect(_speed_body.setEnabled)
            except (RuntimeError, TypeError):
                pass
            _speed_body.setEnabled(True)
            # QSS hook for the compact speed controls (theme.qss).
            _speed_body.setObjectName("speed-body")
            self._speed_body = _speed_body
        self._speed_toggle.setChecked(True)
        self._speed = QDoubleSpinBox()
        self._speed.setObjectName("speed-spin")
        self._speed.setRange(0.25, 4.0)
        self._speed.setSingleStep(0.05)
        self._speed.setDecimals(2)
        self._speed.setSuffix("x")
        self._speed.setValue(1.0)
        self._speed.setToolTip("Clip speed: 0.25x slow motion to 4.0x fast motion")
        speed_box.addWidget(QLabel("Playback speed"))
        speed_box.addWidget(self._speed)
        # 2x2 grid: four presets in one row overflow the narrow dock.
        preset_row = QGridLayout()
        preset_row.setSpacing(3)
        self._speed_presets: Dict[float, QPushButton] = {}
        for _index, _preset in enumerate((0.25, 0.5, 1.0, 2.0)):
            _btn = QPushButton(f"{_preset:.2f}x" if _preset == 0.25 else f"{_preset:.1f}x")
            _btn.setObjectName(
                "speed-preset-" + f"{_preset:.2f}".replace(".", "_")
            )
            _btn.setProperty("speedPreset", True)
            _btn.clicked.connect(
                lambda _checked=False, v=_preset: self._set_speed_preset(v)
            )
            preset_row.addWidget(_btn, _index // 2, _index % 2)
            self._speed_presets[_preset] = _btn
        speed_box.addLayout(preset_row)
        # Wrapping checkbox: the full label stays on the widget (pinned by
        # tests) but paints on multiple lines instead of being clipped at
        # the dock's right edge.
        self._smooth_slowmo = _WrappingCheckBox(
            "Smooth Slow-Mo (Optical Flow / minterpolate)"
        )
        self._smooth_slowmo.setObjectName("smooth-slowmo-check")
        self._smooth_slowmo.setToolTip(
            "Optical Flow / minterpolate: interpolate frames on export "
            "when speed is below 1.0x. Live preview stays fast and never "
            "runs optical flow."
        )
        speed_box.addWidget(self._smooth_slowmo)
        self._speed_duration = QLabel("")
        self._speed_duration.setObjectName("muted-label")
        self._speed_duration.setWordWrap(True)
        speed_box.addWidget(self._speed_duration)
        self._speed_reset_btn = QPushButton("Reset Speed")
        self._speed_reset_btn.setObjectName("speed-reset-btn")
        self._speed_reset_btn.clicked.connect(self._reset_speed)
        speed_box.addWidget(self._speed_reset_btn)
        self._speed.valueChanged.connect(self._on_speed_changed)
        self._in_point.valueChanged.connect(
            lambda _v=0: self._update_speed_duration()
        )
        self._out_point.valueChanged.connect(
            lambda _v=0: self._update_speed_duration()
        )
        self._update_speed_duration()

        # Text overlay (core/text_styles TextStyle via drawtext).
        self._text_toggle, text_box = self._group(form, "text", "Text Overlay")
        self._text_field = QLineEdit()
        self._text_field.setPlaceholderText("Overlay text")
        text_box.addWidget(self._text_field)
        text_row = QHBoxLayout()
        self._text_size = QSpinBox()
        self._text_size.setRange(8, 200)
        self._text_size.setValue(48)
        self._text_pos = QComboBox()
        self._text_pos.addItems([p.title() for p in POSITIONS])
        text_row.addWidget(QLabel("Size"))
        text_row.addWidget(self._text_size)
        text_row.addWidget(QLabel("Position"))
        text_row.addWidget(self._text_pos, 1)
        text_box.addLayout(text_row)

        # Chroma key (core/chroma chromakey filter).
        self._chroma_toggle, chroma_box = self._group(
            form, "chroma", "Chroma Key"
        )
        self._chroma_color = QComboBox()
        self._chroma_color.addItems(["green", "blue", "white", "black"])
        chroma_box.addWidget(self._chroma_color)
        self._chroma_sim, self._chroma_sim_out = self._slider_row(
            chroma_box, "Similarity", 0, 100, 20
        )
        self._chroma_sim.valueChanged.connect(
            lambda v: self._chroma_sim_out.setText(f"{v / 100.0:.2f}")
        )
        self._chroma_blend, self._chroma_blend_out = self._slider_row(
            chroma_box, "Blend", 0, 100, 5
        )
        self._chroma_blend.valueChanged.connect(
            lambda v: self._chroma_blend_out.setText(f"{v / 100.0:.2f}")
        )

        # Color grade (same six fields as the Color panel).
        self._grade_toggle, grade_box = self._group(
            form, "grade", "Color Grade"
        )
        self._grade_sliders: Dict[str, QSlider] = {}
        self._grade_readouts: Dict[str, QLabel] = {}
        for name, low, high, value in _GRADE_SPECS:
            slider, readout = self._slider_row(
                grade_box, name.title(), low, high, value
            )
            readout.setText(f"{value / 100.0:.2f}")
            slider.valueChanged.connect(
                lambda _v, n=name: self._grade_readouts[n].setText(
                    f"{self._grade_sliders[n].value() / 100.0:.2f}"
                )
            )
            self._grade_sliders[name] = slider
            self._grade_readouts[name] = readout

        # Fades & opacity (consumed by renderer fade filters).
        self._fade_toggle, fade_box = self._group(
            form, "fades", "Fades && Opacity"
        )
        self._opacity, self._opacity_out = self._slider_row(
            fade_box,
            "Opacity",
            0,
            100,
            100,
            stopwatch_btn=self._stopwatch("opacity", "kf-opacity-btn"),
        )
        self._opacity.valueChanged.connect(
            lambda v: self._opacity_out.setText(f"{v / 100.0:.2f}")
        )
        fade_row = QHBoxLayout()
        self._fade_in = QSpinBox()
        self._fade_out = QSpinBox()
        for spin in (self._fade_in, self._fade_out):
            spin.setRange(0, 60000)
            spin.setSuffix(" ms")
        fade_row.addWidget(QLabel("Fade in"))
        fade_row.addWidget(self._fade_in, 1)
        fade_row.addWidget(QLabel("Fade out"))
        fade_row.addWidget(self._fade_out, 1)
        fade_box.addLayout(fade_row)

        # Motion / Transform (scale %, position offsets, rotation;
        # consumed by preview + sequence renderer transform stage).
        self._motion_toggle, motion_box = self._group(
            form, "motion", "Motion / Transform"
        )
        self._motion_scale, self._motion_scale_out = self._slider_row(
            motion_box,
            "Scale",
            10,
            400,
            100,
            stopwatch_btn=self._stopwatch("scale", "kf-scale-btn"),
        )
        self._motion_scale_out.setText("100%")
        self._motion_scale.valueChanged.connect(
            lambda v: self._motion_scale_out.setText(f"{v}%")
        )
        pos_row = QHBoxLayout()
        self._pos_x = QSpinBox()
        self._pos_x.setRange(-7680, 7680)
        self._pos_x.setSuffix(" px")
        self._pos_y = QSpinBox()
        self._pos_y.setRange(-7680, 7680)
        self._pos_y.setSuffix(" px")
        pos_row.addWidget(QLabel("Pos X"))
        pos_row.addWidget(self._pos_x, 1)
        pos_row.addWidget(QLabel("Pos Y"))
        pos_row.addWidget(self._pos_y, 1)
        pos_row.addWidget(self._stopwatch("pos_x", "kf-pos-x-btn"))
        pos_row.addWidget(self._stopwatch("pos_y", "kf-pos-y-btn"))
        motion_box.addLayout(pos_row)
        rotation_row = QHBoxLayout()
        self._rotation = QDoubleSpinBox()
        self._rotation.setRange(-360.0, 360.0)
        self._rotation.setSingleStep(1.0)
        self._rotation.setDecimals(1)
        self._rotation.setSuffix(" deg")
        rotation_row.addWidget(QLabel("Rotation"))
        rotation_row.addWidget(self._rotation, 1)
        motion_box.addLayout(rotation_row)
        self._motion_reset_btn = QPushButton("Reset Transform")
        self._motion_reset_btn.setObjectName("motion-reset-btn")
        self._motion_reset_btn.clicked.connect(self._reset_motion)
        motion_box.addWidget(self._motion_reset_btn)

        # Audio levels (flat volume consumed by the render chain).
        self._audio_toggle, audio_box = self._group(
            form, "audio", "Audio Levels"
        )
        self._volume, self._volume_out = self._slider_row(
            audio_box, "Volume", 0, 200, 100
        )
        self._volume.valueChanged.connect(
            lambda v: self._volume_out.setText(f"{v}%")
        )

        # Audio Enhancement (Phase W3): denoise (afftdn), 3-band EQ and
        # music auto-ducking. Like Speed, the body stays enabled at all
        # times; changing a slider auto-checks the group (and the
        # relevant sub-checkbox) so the value alone takes effect on
        # Apply. Unchecking the group resets every W3 value to identity.
        self._audio_fx_toggle, audio_fx_box = self._group(
            form, "audio_fx", "Audio Enhancement"
        )
        _audio_fx_body = audio_fx_box.parent()
        if _audio_fx_body is not None:
            try:
                self._audio_fx_toggle.toggled.disconnect(
                    _audio_fx_body.setEnabled
                )
            except (RuntimeError, TypeError):
                pass
            _audio_fx_body.setEnabled(True)
        self._denoise_check = QCheckBox("Noise Reduction (Denoise)")
        self._denoise_check.setObjectName("denoise-check")
        self._denoise_check.setToolTip(
            "FFmpeg afftdn noise reduction (applied on export; "
            "live preview keeps EQ/ducking but bypasses denoise for speed)"
        )
        audio_fx_box.addWidget(self._denoise_check)
        self._denoise_strength, self._denoise_strength_out = self._slider_row(
            audio_fx_box, "Denoise Strength", 0, 100, 50
        )
        self._denoise_strength.setObjectName("denoise-strength-slider")
        self._denoise_strength_out.setText("50%")
        self._denoise_strength.valueChanged.connect(self._on_denoise_strength_changed)
        self._eq_bass, self._eq_bass_out = self._slider_row(
            audio_fx_box, "Bass", -12, 12, 0
        )
        self._eq_bass.setObjectName("eq-bass-slider")
        self._eq_bass_out.setText("0 dB")
        self._eq_bass.valueChanged.connect(
            lambda v: self._on_eq_changed(self._eq_bass_out, v)
        )
        self._eq_mid, self._eq_mid_out = self._slider_row(
            audio_fx_box, "Mid", -12, 12, 0
        )
        self._eq_mid.setObjectName("eq-mid-slider")
        self._eq_mid_out.setText("0 dB")
        self._eq_mid.valueChanged.connect(
            lambda v: self._on_eq_changed(self._eq_mid_out, v)
        )
        self._eq_treble, self._eq_treble_out = self._slider_row(
            audio_fx_box, "Treble", -12, 12, 0
        )
        self._eq_treble.setObjectName("eq-treble-slider")
        self._eq_treble_out.setText("0 dB")
        self._eq_treble.valueChanged.connect(
            lambda v: self._on_eq_changed(self._eq_treble_out, v)
        )
        self._duck_check = QCheckBox("Music Auto-Ducking (Duck under dialogue)")
        self._duck_check.setObjectName("duck-check")
        self._duck_check.setToolTip(
            "Lower this (music) clip automatically while non-ducked "
            "dialogue (typically A1) is playing, via sidechaincompress"
        )
        audio_fx_box.addWidget(self._duck_check)
        self._duck_amount, self._duck_amount_out = self._slider_row(
            audio_fx_box, "Duck Amount", -24, 0, -12
        )
        self._duck_amount.setObjectName("duck-amount-slider")
        self._duck_amount_out.setText("-12 dB")
        self._duck_amount.valueChanged.connect(self._on_duck_amount_changed)
        self._audio_fx_reset_btn = QPushButton("Reset Audio FX")
        self._audio_fx_reset_btn.setObjectName("audio-fx-reset-btn")
        self._audio_fx_reset_btn.clicked.connect(self._reset_audio_fx)
        audio_fx_box.addWidget(self._audio_fx_reset_btn)

        scroll.setWidget(body)
        layout.addWidget(scroll, 1)

        apply_btn = QPushButton("Apply to Clip")
        apply_btn.setObjectName("primary-action")
        apply_btn.clicked.connect(self._apply)
        layout.addWidget(apply_btn)

    def eventFilter(self, watched, event) -> bool:
        # Keep the Speed / Duration controls inside the visible dock:
        # other groups can force the scroll content wider than the
        # viewport, which would push the presets/label off the right edge.
        scroll = getattr(self, "_scroll", None)
        if (
            scroll is not None
            and watched is scroll.viewport()
            and event.type() == QEvent.Resize
        ):
            width = event.size().width()
            # Cap the scroll content itself: the widest effect group
            # otherwise forces a horizontal scrollbar, pushing the lower
            # rows (Color Grade / Tint) and Reset Speed under the dock
            # edge or the vertical scrollbar.
            content = scroll.widget()
            if content is not None:
                content.setMaximumWidth(width)
            body = getattr(self, "_speed_body", None)
            if body is not None:
                body.setMaximumWidth(max(140, width - 16))
        return super().eventFilter(watched, event)

    def connect_signals(self) -> None:
        pass

    def set_clip(self, data: Optional[Dict[str, Any]]) -> None:
        """Populate the panel from clip data (or clear it)."""
        self._clip_id = str(data.get("id")) if data and data.get("id") else None
        if not data:
            self._name.setText("No clip selected")
            self._path.setText("")
            self._info.setText("")
            self._keyframes = {}
            self._clip_start_ms = 0
            self._clip_duration_ms = 0
            self._speed.setValue(1.0)
            self._smooth_slowmo.setChecked(False)
            self._speed_toggle.setChecked(False)
            self._reset_audio_fx()
            self._audio_fx_toggle.setChecked(False)
            self._sync_stopwatches()
            return
        self._name.setText(str(data.get("name", "Clip")))
        self._path.setText(str(data.get("path", "")))
        _raw_start = data.get("start")
        if _raw_start is None:
            _raw_start = data.get("start_ms", 0)
        start = int(_raw_start or 0)
        duration = int(data.get("duration", 0))
        self._clip_start_ms = start
        self._clip_duration_ms = duration
        self._keyframes = copy.deepcopy(data.get("keyframes") or {})
        in_point = int(data.get("in_point_ms", 0))
        out_point = int(data.get("out_point_ms", duration))
        self._in_point.setValue(in_point)
        self._out_point.setValue(max(in_point, out_point))
        self._speed.setValue(float(data.get("speed", 1.0)))
        self._smooth_slowmo.setChecked(_as_bool(data.get("smooth_slowmo", False)))
        # Speed is a core clip property (not an optional effect), so
        # its group stays expanded/enabled for every selected clip;
        # unchecking it still resets speed on Apply (see _apply).
        self._speed_toggle.setChecked(True)
        self._update_speed_duration()
        self._info.setText(
            f"Track {data.get('track_index', 0)}  |  Start {start} ms  |  "
            f"Duration {duration} ms"
        )

        # Text overlay: text_style wins; legacy text_overlay is honoured.
        ts_data = data.get("text_style")
        if isinstance(ts_data, dict):
            style = style_from_dict(ts_data)
        elif data.get("text_overlay"):
            style = style_from_dict({"text": str(data["text_overlay"])})
        else:
            style = TextStyle()
        self._base_text = style.to_dict()
        draft = self._text_drafts.get(self._clip_id, "")
        self._text_field.setText(str(style.text) or draft)
        self._text_size.setValue(int(style.size))
        position = str(style.position).title()
        if self._text_pos.findText(position) < 0:
            self._text_pos.addItem(position)
        self._text_pos.setCurrentText(position)
        self._text_toggle.setChecked(bool(style.text))

        # Chroma key.
        chroma = normalize_chroma(data.get("chroma"))
        color = str(chroma.color)
        if self._chroma_color.findText(color) < 0:
            self._chroma_color.addItem(color)
        self._chroma_color.setCurrentText(color)
        self._chroma_sim.setValue(int(round(chroma.similarity * 100)))
        self._chroma_sim_out.setText(f"{chroma.similarity:.2f}")
        self._chroma_blend.setValue(int(round(chroma.blend * 100)))
        self._chroma_blend_out.setText(f"{chroma.blend:.2f}")
        self._chroma_toggle.setChecked(bool(chroma.enabled))

        # Color grade: enabled when the clip carries a grade dict.
        grade_data = data.get("grade")
        grade = normalize_grade(grade_data)
        for name, slider in self._grade_sliders.items():
            value = getattr(grade, name)
            slider.setValue(int(round(value * 100)))
            self._grade_readouts[name].setText(f"{value:.2f}")
        self._grade_toggle.setChecked(isinstance(grade_data, dict))

        # Fades & opacity.
        opacity = max(0.0, min(1.0, _as_float(data.get("opacity"), 1.0)))
        fade_in = max(0, int(_as_float(data.get("fade_in_ms"), 0.0)))
        fade_out = max(0, int(_as_float(data.get("fade_out_ms"), 0.0)))
        self._opacity.setValue(int(round(opacity * 100)))
        self._opacity_out.setText(f"{opacity:.2f}")
        self._fade_in.setValue(fade_in)
        self._fade_out.setValue(fade_out)
        self._fade_toggle.setChecked(
            opacity < 1.0
            or fade_in > 0
            or fade_out > 0
            or bool(self._keyframes.get("opacity"))
        )

        # Audio levels.
        volume = max(0.0, _as_float(data.get("volume"), 1.0))
        percent = max(0, min(200, int(round(volume * 100))))
        self._volume.setValue(percent)
        self._volume_out.setText(f"{percent}%")
        self._audio_toggle.setChecked(abs(volume - 1.0) > 1e-9)

        # Audio Enhancement (Phase W3).
        _fx_denoise_on = _as_bool(data.get("denoise_enabled", False))
        _fx_strength = max(
            0, min(100, int(round(_as_float(data.get("denoise_strength"), 50.0))))
        )
        _fx_bass = max(-12, min(12, int(round(_as_float(data.get("eq_bass_db"), 0.0)))))
        _fx_mid = max(-12, min(12, int(round(_as_float(data.get("eq_mid_db"), 0.0)))))
        _fx_treble = max(
            -12, min(12, int(round(_as_float(data.get("eq_treble_db"), 0.0))))
        )
        _fx_duck_on = _as_bool(data.get("duck_under_dialogue", False))
        _fx_duck_amt = max(
            -24, min(0, int(round(_as_float(data.get("duck_amount_db"), -12.0))))
        )
        self._denoise_strength.setValue(_fx_strength)
        self._denoise_strength_out.setText(f"{_fx_strength}%")
        self._eq_bass.setValue(_fx_bass)
        self._eq_bass_out.setText(f"{_fx_bass} dB")
        self._eq_mid.setValue(_fx_mid)
        self._eq_mid_out.setText(f"{_fx_mid} dB")
        self._eq_treble.setValue(_fx_treble)
        self._eq_treble_out.setText(f"{_fx_treble} dB")
        self._duck_amount.setValue(_fx_duck_amt)
        self._duck_amount_out.setText(f"{_fx_duck_amt} dB")
        # Explicit final state (slider handlers auto-checked above).
        self._denoise_check.setChecked(_fx_denoise_on)
        self._duck_check.setChecked(_fx_duck_on)
        self._audio_fx_toggle.setChecked(
            _fx_denoise_on
            or _fx_duck_on
            or _fx_bass != 0
            or _fx_mid != 0
            or _fx_treble != 0
        )

        # Motion / Transform.
        m_scale = max(0.1, min(4.0, _as_float(data.get("scale"), 1.0)))
        m_pos_x = int(_as_float(data.get("pos_x"), 0.0))
        m_pos_y = int(_as_float(data.get("pos_y"), 0.0))
        m_rotation = _as_float(data.get("rotation"), 0.0)
        m_percent = int(round(m_scale * 100))
        self._motion_scale.setValue(m_percent)
        self._motion_scale_out.setText(f"{m_percent}%")
        self._pos_x.setValue(m_pos_x)
        self._pos_y.setValue(m_pos_y)
        self._rotation.setValue(max(-360.0, min(360.0, m_rotation)))
        self._motion_toggle.setChecked(
            abs(m_scale - 1.0) > 1e-9
            or m_pos_x != 0
            or m_pos_y != 0
            or abs(m_rotation) > 1e-9
            or bool(self._keyframes.get("scale"))
            or bool(self._keyframes.get("pos_x"))
            or bool(self._keyframes.get("pos_y"))
        )
        self._sync_stopwatches()
        self._refresh_keyframed_widgets()

    def _local_ms(self) -> int:
        local = self._playhead_ms - self._clip_start_ms
        if self._clip_duration_ms > 0:
            local = max(0, min(self._clip_duration_ms, local))
        return max(0, local)

    def _widget_value(self, param: str) -> float:
        if param == "scale":
            return self._motion_scale.value() / 100.0
        if param == "pos_x":
            return float(self._pos_x.value())
        if param == "pos_y":
            return float(self._pos_y.value())
        return self._opacity.value() / 100.0

    def _set_widget_value(self, param: str, value: float) -> None:
        if param == "scale":
            percent = max(10, min(400, int(round(value * 100))))
            self._motion_scale.setValue(percent)
            self._motion_scale_out.setText(f"{percent}%")
        elif param == "pos_x":
            self._pos_x.setValue(int(round(value)))
        elif param == "pos_y":
            self._pos_y.setValue(int(round(value)))
        elif param == "opacity":
            percent = max(0, min(100, int(round(value * 100))))
            self._opacity.setValue(percent)
            self._opacity_out.setText(f"{percent / 100.0:.2f}")

    def _sync_stopwatches(self) -> None:
        for param, button in self._kf_buttons.items():
            button.blockSignals(True)
            button.setChecked(bool(self._keyframes.get(param)))
            button.blockSignals(False)

    def _refresh_keyframed_widgets(self) -> None:
        if not self._keyframes:
            return
        try:
            tracks = keyframes_from_data(self._keyframes)
        except Exception:
            return
        local = self._local_ms()
        for param, track in tracks.items():
            if param in ("scale", "pos_x", "pos_y", "opacity") and track.keyframes:
                self._set_widget_value(param, track.evaluate(local))

    def set_playhead_ms(self, position_ms: int) -> None:
        self._playhead_ms = int(position_ms or 0)
        self._refresh_keyframed_widgets()

    def _on_stopwatch(self, param: str) -> None:
        button = self._kf_buttons.get(param)
        if self._clip_id is None:
            if button is not None:
                button.blockSignals(True)
                button.setChecked(False)
                button.blockSignals(False)
            return
        local = self._local_ms()
        tracks = keyframes_from_data(self._keyframes)
        track = tracks.get(param)
        if track is None:
            track = KeyframeTrack(param)
        if track.remove_keyframe_at(local):
            pass
        else:
            track.add_keyframe(local, self._widget_value(param), "linear")
            if param == "opacity":
                self._fade_toggle.setChecked(True)
            else:
                self._motion_toggle.setChecked(True)
        tracks[param] = track
        self._keyframes = keyframes_to_data(
            {name: item for name, item in tracks.items() if item.keyframes}
        )
        self._sync_stopwatches()

    def _on_speed_changed(self, value: float) -> None:
        if abs(float(value) - 1.0) > 1e-9:
            self._speed_toggle.setChecked(True)
        self._update_speed_duration()

    def _update_speed_duration(self) -> None:
        try:
            speed = float(self._speed.value())
            span = max(0, self._out_point.value() - self._in_point.value())
        except Exception:
            return
        if speed > 0 and span > 0:
            self._speed_duration.setText(
                f"Timeline duration: {int(round(span / speed))} ms "
                f"at {speed:.2f}x"
            )
        else:
            self._speed_duration.setText("")

    def _set_speed_preset(self, value: float) -> None:
        self._speed.setValue(float(value))
        self._speed_toggle.setChecked(True)
        self._update_speed_duration()

    def _reset_speed(self) -> None:
        """Restore speed widgets to identity (1.0x, no smooth slow-mo)."""
        self._speed.setValue(1.0)
        self._smooth_slowmo.setChecked(False)
        self._update_speed_duration()

    def _on_denoise_strength_changed(self, value: int) -> None:
        self._denoise_strength_out.setText(f"{value}%")
        if value > 0:
            self._denoise_check.setChecked(True)
            self._audio_fx_toggle.setChecked(True)

    def _on_eq_changed(self, readout, value: int) -> None:
        readout.setText(f"{value} dB")
        self._audio_fx_toggle.setChecked(True)

    def _on_duck_amount_changed(self, value: int) -> None:
        self._duck_amount_out.setText(f"{value} dB")
        self._duck_check.setChecked(True)
        self._audio_fx_toggle.setChecked(True)

    def _reset_audio_fx(self) -> None:
        """Restore Audio Enhancement widgets to identity values."""
        self._denoise_strength.setValue(50)
        self._denoise_strength_out.setText("50%")
        self._eq_bass.setValue(0)
        self._eq_bass_out.setText("0 dB")
        self._eq_mid.setValue(0)
        self._eq_mid_out.setText("0 dB")
        self._eq_treble.setValue(0)
        self._eq_treble_out.setText("0 dB")
        self._duck_amount.setValue(-12)
        self._duck_amount_out.setText("-12 dB")
        # Uncheck last: slider handlers auto-check on change.
        self._denoise_check.setChecked(False)
        self._duck_check.setChecked(False)

    def _reset_motion(self) -> None:
        """Restore Motion/Transform widgets to identity values."""
        self._motion_scale.setValue(100)
        self._pos_x.setValue(0)
        self._pos_y.setValue(0)
        self._rotation.setValue(0.0)
        for param in ("scale", "pos_x", "pos_y"):
            self._keyframes.pop(param, None)
        self._sync_stopwatches()

    def _apply(self) -> None:
        if self._clip_id is None:
            return
        self._text_drafts[self._clip_id] = self._text_field.text()

        if self._text_toggle.isChecked() and self._text_field.text().strip():
            text_data = dict(self._base_text)
            text_data.update(
                {
                    "text": self._text_field.text(),
                    "size": int(self._text_size.value()),
                    "position": self._text_pos.currentText().lower(),
                }
            )
            text_style: Optional[Dict[str, Any]] = style_from_dict(
                text_data
            ).to_dict()
        else:
            text_style = None

        chroma = normalize_chroma(
            {
                "enabled": self._chroma_toggle.isChecked(),
                "color": self._chroma_color.currentText(),
                "similarity": self._chroma_sim.value() / 100.0,
                "blend": self._chroma_blend.value() / 100.0,
            }
        ).to_dict()

        if self._grade_toggle.isChecked():
            grade: Optional[Dict[str, Any]] = normalize_grade(
                {
                    name: slider.value() / 100.0
                    for name, slider in self._grade_sliders.items()
                }
            ).to_dict()
        else:
            grade = None

        if self._fade_toggle.isChecked():
            opacity = self._opacity.value() / 100.0
            fade_in = int(self._fade_in.value())
            fade_out = int(self._fade_out.value())
        else:
            opacity, fade_in, fade_out = 1.0, 0, 0

        volume = (
            self._volume.value() / 100.0
            if self._audio_toggle.isChecked()
            else 1.0
        )

        if self._motion_toggle.isChecked():
            motion_scale = self._motion_scale.value() / 100.0
            motion_pos_x = int(self._pos_x.value())
            motion_pos_y = int(self._pos_y.value())
            motion_rotation = float(self._rotation.value())
        else:
            motion_scale, motion_pos_x = 1.0, 0
            motion_pos_y, motion_rotation = 0, 0.0

        kf_out = copy.deepcopy(self._keyframes)
        if not self._motion_toggle.isChecked():
            for _param in ("scale", "pos_x", "pos_y"):
                kf_out.pop(_param, None)
        if not self._fade_toggle.isChecked():
            kf_out.pop("opacity", None)

        if self._speed_toggle.isChecked():
            speed_value = float(self._speed.value())
            smooth_slowmo = bool(self._smooth_slowmo.isChecked())
        else:
            speed_value, smooth_slowmo = 1.0, False

        if self._audio_fx_toggle.isChecked():
            fx_denoise_enabled = bool(self._denoise_check.isChecked())
            fx_denoise_strength = float(self._denoise_strength.value())
            fx_eq_bass = float(self._eq_bass.value())
            fx_eq_mid = float(self._eq_mid.value())
            fx_eq_treble = float(self._eq_treble.value())
            fx_duck_on = bool(self._duck_check.isChecked())
            fx_duck_amount = float(self._duck_amount.value())
        else:
            fx_denoise_enabled = False
            fx_denoise_strength = 50.0
            fx_eq_bass = fx_eq_mid = fx_eq_treble = 0.0
            fx_duck_on = False
            fx_duck_amount = -12.0

        self.properties_changed.emit(
            {
                "id": self._clip_id,
                "keyframes": kf_out,
                "speed": speed_value,
                "smooth_slowmo": smooth_slowmo,
                "denoise_enabled": fx_denoise_enabled,
                "denoise_strength": fx_denoise_strength,
                "eq_bass_db": fx_eq_bass,
                "eq_mid_db": fx_eq_mid,
                "eq_treble_db": fx_eq_treble,
                "duck_under_dialogue": fx_duck_on,
                "duck_amount_db": fx_duck_amount,
                "in_point_ms": self._in_point.value(),
                "out_point_ms": self._out_point.value(),
                "opacity": opacity,
                "fade_in_ms": fade_in,
                "fade_out_ms": fade_out,
                "chroma": chroma,
                "text_style": text_style,
                "grade": grade,
                "volume": volume,
                "scale": motion_scale,
                "pos_x": motion_pos_x,
                "pos_y": motion_pos_y,
                "rotation": motion_rotation,
            }
        )


# Backwards-compatible name: the panel was "Properties" before Phase 4.
PropertiesPanel = EffectControlsPanel


class ColorPanel(BasePanel):
    """Color controls that feed the export grade filter chain."""

    grade_changed = Signal(dict)
    lut_path_changed = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)

    def _section_header(self, layout: QVBoxLayout, text: str) -> QToolButton:
        header = QToolButton()
        header.setObjectName("lumetri-section")
        header.setText(text)
        # Without this the button defaults to IconOnly and the label
        # is never painted or sized for (Phase-4 GUI probe found the
        # headers rendering as bare chevron boxes).
        header.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        header.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Fixed
        )
        header.setCheckable(True)
        header.setChecked(True)
        header.setArrowType(Qt.DownArrow)
        header.toggled.connect(
            lambda on, h=header: h.setArrowType(
                Qt.DownArrow if on else Qt.RightArrow
            )
        )
        layout.addWidget(header)
        return header

    def setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)
        title = QLabel("Color")
        title.setObjectName("panel-title")
        layout.addWidget(title)

        self._sliders: Dict[str, Any] = {}
        self._readouts: Dict[str, QLabel] = {}
        self._grade_defaults: Dict[str, int] = {}

        # Lumetri-style collapsible sections (Phase 4). The engine's
        # grade has exactly the six fields below, so there is no
        # Creative section to offer (plan decision D2).
        basic_header = self._section_header(layout, "Basic Correction")
        basic_body = QWidget()
        basic = QVBoxLayout(basic_body)
        basic.setContentsMargins(0, 0, 0, 0)
        basic.setSpacing(3)
        for name, low, high, value in _GRADE_SPECS:
            row = QHBoxLayout()
            slider = QSlider(Qt.Horizontal)
            slider.setRange(low, high)
            slider.setValue(value)
            slider.valueChanged.connect(lambda _v, n=name: self._emit_grade())
            slider.installEventFilter(self)
            readout = QLabel(f"{value / 100.0:.2f}")
            readout.setFixedWidth(42)
            row.addWidget(QLabel(name.title()), 1)
            row.addWidget(slider, 2)
            row.addWidget(readout)
            basic.addLayout(row)
            self._sliders[name] = slider
            self._readouts[name] = readout
            self._grade_defaults[name] = value
        layout.addWidget(basic_body)
        basic_header.toggled.connect(basic_body.setVisible)
        self._basic_header = basic_header
        self._basic_body = basic_body

        reset = QPushButton("Reset Color")
        reset.clicked.connect(self.reset)
        layout.addWidget(reset)

        # LUT import (C3): a .cube file applied via ffmpeg lut3d in
        # both preview and export, after the grade sliders above.
        self._lut_path: Optional[str] = None
        lut_header = self._section_header(layout, "LUT")
        lut_body = QWidget()
        lut_box = QVBoxLayout(lut_body)
        lut_box.setContentsMargins(0, 0, 0, 0)
        lut_box.setSpacing(3)
        lut_box.addWidget(QLabel("LUT (.cube):"))
        self._lut_label = QLabel("No LUT")
        lut_box.addWidget(self._lut_label)
        lut_row = QHBoxLayout()
        import_lut = QPushButton("Import LUT...")
        import_lut.clicked.connect(self._import_lut)
        clear_lut = QPushButton("Clear LUT")
        clear_lut.clicked.connect(self._clear_lut)
        lut_row.addWidget(import_lut, 1)
        lut_row.addWidget(clear_lut, 1)
        lut_box.addLayout(lut_row)
        layout.addWidget(lut_body)
        lut_header.toggled.connect(lut_body.setVisible)
        self._lut_header = lut_header
        self._lut_body = lut_body
        layout.addStretch(1)

    def eventFilter(self, watched, event) -> bool:
        # Premiere pattern: double-click a slider to reset it to its
        # default (valueChanged then re-emits the grade as usual).
        if event.type() == QEvent.MouseButtonDblClick:
            for name, slider in self._sliders.items():
                if watched is slider:
                    slider.setValue(self._grade_defaults.get(name, 0))
                    return True
        return super().eventFilter(watched, event)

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
