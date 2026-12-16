"""Export Panel for Talib Video Studio.

Provides effect controls and export configuration with FFmpeg integration.
"""

from __future__ import annotations

import math
import threading
from pathlib import Path
from typing import Optional, Dict, Any, List
from PySide6.QtCore import Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QCheckBox,
    QLabel,
    QComboBox,
    QSpinBox,
    QSlider,
    QPushButton,
    QFrame,
    QLineEdit,
    QDoubleSpinBox,
    QFileDialog,
    QMessageBox,
    QProgressBar,
    QTextEdit,
    QScrollArea,
)

from src.core.text_styles import (
    POSITIONS,
    TEXT_PRESETS,
    style_from_preset,
)
from src.core.render_presets import preset_choices, preset_to_export_settings
from src.core.grading import normalize_grade
from src.core.chroma import CHROMA_PRESETS, normalize_chroma
from src.core.proxy import normalize_proxy
from src.core.export_helpers import (
    EXPORT_GUARD,
    merge_export_settings,
    sequence_render_geometry,
)
from src.core.ffmpeg_capabilities import (
    ENCODER_CHOICES,
    H264_HW_ENCODERS,
    hardware_status,
    human_status_from_works,
    usable_hardware_encoders,
)
from src.ui.panels.base_panel import BasePanel
from src.core.sequence_renderer import SequenceRenderer
from src.utils.ffmpeg import (
    FFmpegExporter,
    ExportWorkerThread,
    SequenceRenderWorker,
    export_kwargs,
)
from src.utils.ffmpeg_manager import FFmpegManager


def set_combo_item_enabled(combo: QComboBox, index: int, enabled: bool) -> None:
    """Enable/disable one combo entry (QComboBox has no per-item API)."""
    model = combo.model()
    item = model.item(index) if hasattr(model, "item") else None
    if item is not None:
        item.setEnabled(enabled)
from src.app.project import MediaClip
from src.ui.colors import expand


def _num_or(value: Any, default: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if result != result or result in (float("inf"), float("-inf")):
        return default
    return result


def _safe_spin_value(value: Any, default: int) -> int:
    """Coerce to a finite int for QSpinBox; fall back to *default*."""
    try:
        result = int(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return default
    if result != result:
        return default
    return result


class ExportPanel(BasePanel):
    """Export Panel with effect controls and export configuration."""

    export_settings_changed = Signal(dict)
    export_started = Signal()
    export_progress = Signal(float)
    export_completed = Signal(bool, str)
    proxy_requested = Signal(str)
    _encoders_found = Signal(dict)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._exporter: Optional[FFmpegExporter] = None
        self._export_thread: Optional[ExportWorkerThread] = None
        self._current_settings: Dict[str, Any] = {}
        self._lut_path: Optional[str] = None
        self._is_exporting = False
        self._export_complete_box: Optional[QMessageBox] = None
        self._applying_settings = False
        self._ffmpeg_manager: Optional[FFmpegManager] = None
        self._sequence_provider: Optional[Any] = None
        self._proxy_manager: Optional[Any] = None

    def set_proxy_manager(self, manager: Any) -> None:
        """Share the proxy manager so panel exports can use proxies."""
        self._proxy_manager = manager

    def set_ffmpeg_manager(self, manager: FFmpegManager) -> None:
        """Use the shared FFmpeg manager for validation and export."""
        self._ffmpeg_manager = manager
        self._refresh_encoders()

    def _ffmpeg_binary(self) -> str:
        """Return the FFmpeg binary the export will actually use."""
        if self._ffmpeg_manager is not None:
            return self._ffmpeg_manager.resolve("ffmpeg") or "ffmpeg"
        return str(self._current_settings.get("ffmpeg_path") or "ffmpeg")

    def _refresh_encoders(self) -> None:
        """List the hardware encoders that really work on this machine.

        The verification runs a real test encode per encoder, so it happens
        off the GUI thread and the combo is filled when the result arrives.
        """
        if not hasattr(self, "_encoder_combo"):
            return
        binary = self._ffmpeg_binary()
        threading.Thread(
            target=self._probe_encoders, args=(binary,), daemon=True
        ).start()

    def _probe_encoders(self, binary: str) -> None:
        try:
            works = hardware_status(binary)
        except Exception:  # pragma: no cover - defensive, ffmpeg may be absent
            works = {name: False for name in H264_HW_ENCODERS}
        self._encoders_found.emit(works)

    def _apply_encoders(self, works: Any) -> None:
        """Enable verified GPU entries and show the detected status.

        Accepts the probe dict ``{codec: works}`` (current) or a legacy
        list of working encoder names (older callers/tests). Auto and CPU
        stay selectable no matter what the probe found.
        """
        combo = self._encoder_combo
        if isinstance(works, dict):
            works_map = {str(k): bool(v) for k, v in works.items()}
        else:  # legacy list of encoder names that work
            works_map = {str(name): True for name in (works or [])}
        current_data = combo.currentData()
        combo.blockSignals(True)
        for index in range(combo.count()):
            data = combo.itemData(index)
            if data in H264_HW_ENCODERS:
                set_combo_item_enabled(
                    combo, index, bool(works_map.get(str(data)))
                )
        if current_data is not None:
            restored = combo.findData(current_data)
            if restored >= 0:
                combo.setCurrentIndex(restored)
        if hasattr(self, "_encoder_status_label"):
            self._encoder_status_label.setText(
                human_status_from_works(works_map)
            )
        combo.blockSignals(False)

    def _select_encoder_data(self, data: str) -> bool:
        """Select the combo item whose data token matches; report success."""
        index = self._encoder_combo.findData(data)
        if index < 0:
            return False
        self._encoder_combo.setCurrentIndex(index)
        return True

    def set_sequence_provider(self, provider: Any) -> None:
        """Provide the current timeline state for sequence rendering."""
        self._sequence_provider = provider

    def setup_ui(self) -> None:
        """Build the export panel UI with Premiere Pro-inspired dark theme."""
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(4)

        header = QLabel("Export Panel")
        header.setObjectName("panel-title")
        header.setStyleSheet(expand("font-weight: bold; font-size: 14px; color: var(--panel-header-fg);"))
        main_layout.addWidget(header)

        # Scroll area keeps the Export button reachable in short docks
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        scroll.setWidget(content)
        main_layout.addWidget(scroll)

        # Settings
        settings_frame = QFrame()
        settings_frame.setObjectName("panel-container")
        settings_frame.setStyleSheet(expand("background-color: var(--bg-light); border: 1px solid var(--border-dark);"))
        settings_layout = QVBoxLayout(settings_frame)
        settings_layout.setContentsMargins(8, 8, 8, 8)

        # Render preset
        self._render_preset_labels = preset_choices()
        self._render_preset_combo = QComboBox()
        self._render_preset_combo.addItems(list(self._render_preset_labels))
        self._render_preset_combo.currentTextChanged.connect(
            self._apply_render_preset
        )
        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Render preset:"))
        preset_row.addWidget(self._render_preset_combo, 1)
        settings_layout.addLayout(preset_row)

        # Resolution
        res_layout = QHBoxLayout()
        self._resolution_combo = QComboBox()
        self._resolution_combo.addItems(["1920x1080", "1280x720", "1080x1920"])
        res_layout.addWidget(QLabel("Resolution:"))
        res_layout.addWidget(self._resolution_combo, 1)
        settings_layout.addLayout(res_layout)

        # Encoder (Auto = verified GPU when available, else libx264)
        encoder_layout = QHBoxLayout()
        self._encoder_combo = QComboBox()
        self._encoder_combo.setObjectName("encoder-combo")
        for label, token in ENCODER_CHOICES:
            self._encoder_combo.addItem(label, token)
        self._encoders_found.connect(self._apply_encoders)
        encoder_layout.addWidget(QLabel("Video Encoder:"))
        encoder_layout.addWidget(self._encoder_combo, 1)
        settings_layout.addLayout(encoder_layout)

        self._encoder_status_label = QLabel("Detecting hardware encoders...")
        self._encoder_status_label.setObjectName("encoder-status-label")
        settings_layout.addWidget(self._encoder_status_label)

        # FPS
        fps_layout = QHBoxLayout()
        self._fps_spin = QSpinBox()
        self._fps_spin.setRange(15, 60)
        self._fps_spin.setValue(30)
        fps_layout.addWidget(QLabel("FPS:"))
        fps_layout.addWidget(self._fps_spin, 1)
        settings_layout.addLayout(fps_layout)

        self._slider_readouts = {}

        def signed(value: int) -> str:
            return str(value) if value <= 0 else f"+{value}"

        def slider_row(container, label, low, high, value, fmt):
            row = QHBoxLayout()
            control = QSlider(Qt.Horizontal)
            control.setRange(low, high)
            control.setValue(value)
            readout = QLabel(fmt(value))
            readout.setMinimumWidth(56)
            readout.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            row.addWidget(QLabel(label))
            row.addWidget(control, 1)
            row.addWidget(readout)
            container.addLayout(row)
            self._slider_readouts[control] = readout
            control.valueChanged.connect(
                lambda val, widget=readout, fn=fmt: widget.setText(fn(val))
            )
            return control

        # Speed
        self._speed_slider = slider_row(
            settings_layout, "Speed:", 1, 10, 5, lambda v: f"{v / 5.0:.1f}x"
        )

        # Volume
        self._volume_slider = slider_row(
            settings_layout, "Volume:", 0, 200, 100, lambda v: f"{v}%"
        )

        # Text overlay
        self._text_edit = QLineEdit()
        self._text_edit.setPlaceholderText("Text overlay (optional)")
        settings_layout.addWidget(self._text_edit)

        preset_layout = QHBoxLayout()
        self._preset_combo = QComboBox()
        self._preset_combo.addItems(list(TEXT_PRESETS))
        self._preset_combo.currentTextChanged.connect(self._apply_text_preset)
        preset_layout.addWidget(QLabel("Text preset:"))
        preset_layout.addWidget(self._preset_combo, 1)
        self._position_combo = QComboBox()
        self._position_combo.addItems(list(POSITIONS))
        preset_layout.addWidget(self._position_combo, 1)
        settings_layout.addLayout(preset_layout)

        duration_layout = QHBoxLayout()
        self._start_spin = QDoubleSpinBox()
        self._start_spin.setRange(0.0, 3600.0)
        self._start_spin.setSuffix(" s")
        self._end_spin = QDoubleSpinBox()
        self._end_spin.setRange(0.0, 3600.0)
        self._end_spin.setSuffix(" s")
        duration_layout.addWidget(QLabel("From:"))
        duration_layout.addWidget(self._start_spin, 1)
        duration_layout.addWidget(QLabel("To:"))
        duration_layout.addWidget(self._end_spin, 1)
        settings_layout.addLayout(duration_layout)

        # Subtitle burn-in (F2): cues come from the Captions panel via
        # the sequence provider; when no cues exist this has no effect.
        self._subtitle_burn_in = QCheckBox("Burn subtitles into video")
        self._subtitle_burn_in.setObjectName("subtitle-burn-in-check")
        self._subtitle_burn_in.setChecked(True)
        self._subtitle_burn_in.setToolTip(
            "Burn Captions panel cues into the rendered video"
        )
        settings_layout.addWidget(self._subtitle_burn_in)

        # Color grading
        grade_frame = QFrame()
        grade_frame.setObjectName("panel-container")
        grade_layout = QVBoxLayout(grade_frame)
        grade_layout.addWidget(QLabel("Color Grading:"))
        self._brightness_slider = slider_row(
            grade_layout, "Brightness", -100, 100, 0, signed
        )
        self._contrast_slider = slider_row(
            grade_layout, "Contrast", 0, 200, 100, lambda v: f"{v}%"
        )
        self._saturation_slider = slider_row(
            grade_layout, "Saturation", 0, 200, 100, lambda v: f"{v}%"
        )
        self._vibrance_slider = slider_row(
            grade_layout, "Vibrance", -100, 100, 0, signed
        )
        self._warmth_slider = slider_row(
            grade_layout, "Warmth", -100, 100, 0, signed
        )
        self._tint_slider = slider_row(grade_layout, "Tint", -100, 100, 0, signed)
        settings_layout.addWidget(grade_frame)

        # Chroma key
        chroma_frame = QFrame()
        chroma_frame.setObjectName("panel-container")
        chroma_layout = QVBoxLayout(chroma_frame)
        self._chroma_enabled = QCheckBox("Enable Chroma Key")
        chroma_layout.addWidget(self._chroma_enabled)
        preset_row = QHBoxLayout()
        self._chroma_preset_combo = QComboBox()
        self._chroma_preset_combo.addItems(list(CHROMA_PRESETS))
        self._chroma_preset_combo.currentTextChanged.connect(
            self._apply_chroma_preset
        )
        self._chroma_color_combo = QComboBox()
        self._chroma_color_combo.addItems(["green", "blue", "white", "black"])
        preset_row.addWidget(QLabel("Preset:"))
        preset_row.addWidget(self._chroma_preset_combo, 1)
        preset_row.addWidget(self._chroma_color_combo, 1)
        chroma_layout.addLayout(preset_row)
        self._chroma_similarity_slider = slider_row(
            chroma_layout, "Similarity", 0, 100, 20, lambda v: f"{v}%"
        )
        self._chroma_blend_slider = slider_row(
            chroma_layout, "Blend", 0, 100, 5, lambda v: f"{v}%"
        )
        settings_layout.addWidget(chroma_frame)

        # Proxy editing
        proxy_frame = QFrame()
        proxy_frame.setObjectName("panel-container")
        proxy_layout = QVBoxLayout(proxy_frame)
        self._proxy_enabled = QCheckBox("Use Proxy Media")
        proxy_layout.addWidget(self._proxy_enabled)
        self._proxy_scale_slider = slider_row(
            proxy_layout, "Scale", 10, 100, 50, lambda v: f"{v}%"
        )
        proxy_row = QHBoxLayout()
        self._proxy_resolution_combo = QComboBox()
        self._proxy_resolution_combo.addItems(["960x540", "1280x720", "640x360"])
        proxy_row.addWidget(QLabel("Proxy size:"))
        proxy_row.addWidget(self._proxy_resolution_combo, 1)
        proxy_layout.addLayout(proxy_row)
        self._generate_proxy_btn = QPushButton("Generate Proxy")
        self._generate_proxy_btn.clicked.connect(self._request_proxy)
        proxy_layout.addWidget(self._generate_proxy_btn)
        settings_layout.addWidget(proxy_frame)

        # Export Button
        self._export_btn = QPushButton("Export Video")
        self._export_btn.setObjectName("primary-action")
        self._export_btn.clicked.connect(self._start_export)
        settings_layout.addWidget(self._export_btn)

        content_layout.addWidget(settings_frame)

        # Progress
        self._progress_frame = QFrame()
        self._progress_frame.setObjectName("panel-container")
        self._progress_frame.setStyleSheet(expand("background-color: var(--bg-light); border: 1px solid var(--border-dark);"))
        progress_layout = QVBoxLayout(self._progress_frame)
        self._progress_label = QLabel("Export Status: idle")
        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._status_label = QLabel("")
        self._status_label.setWordWrap(True)
        self._output_label = QLabel("")
        self._output_label.setWordWrap(True)
        self._error_details = QTextEdit()
        self._error_details.setReadOnly(True)
        self._error_details.setMaximumHeight(100)
        self._error_details.setVisible(False)
        self._cancel_btn = QPushButton("Cancel Export")
        self._cancel_btn.clicked.connect(self.cancel_export)
        self._open_folder_btn = QPushButton("Open Output Folder")
        self._open_folder_btn.clicked.connect(self._open_output_folder)
        self._open_folder_btn.setVisible(False)
        progress_layout.addWidget(self._progress_label)
        progress_layout.addWidget(self._progress_bar)
        progress_layout.addWidget(self._status_label)
        progress_layout.addWidget(self._output_label)
        progress_layout.addWidget(self._error_details)
        progress_layout.addWidget(self._cancel_btn)
        progress_layout.addWidget(self._open_folder_btn)
        content_layout.addWidget(self._progress_frame)
        self._progress_frame.setVisible(False)
        self._connect_effect_preview_signals()

    def _connect_effect_preview_signals(self) -> None:
        """Emit settings changes so the Program Monitor refreshes effects."""
        for slider in (
            self._brightness_slider,
            self._contrast_slider,
            self._saturation_slider,
            self._vibrance_slider,
            self._warmth_slider,
            self._tint_slider,
            self._chroma_similarity_slider,
            self._chroma_blend_slider,
            self._volume_slider,
            self._speed_slider,
            self._proxy_scale_slider,
        ):
            slider.valueChanged.connect(self._emit_settings_changed)
        self._chroma_enabled.toggled.connect(self._emit_settings_changed)
        self._proxy_enabled.toggled.connect(self._emit_settings_changed)
        self._subtitle_burn_in.toggled.connect(self._emit_settings_changed)
        for combo in (
            self._chroma_color_combo,
            self._preset_combo,
            self._position_combo,
            self._proxy_resolution_combo,
        ):
            combo.currentTextChanged.connect(self._emit_settings_changed)
        self._text_edit.textChanged.connect(self._emit_settings_changed)
        for spin in (self._start_spin, self._end_spin):
            spin.valueChanged.connect(self._emit_settings_changed)

    def _emit_settings_changed(self, *_args) -> None:
        if self._applying_settings:
            return
        self.export_settings_changed.emit(self.current_settings())

    def connect_signals(self) -> None:
        pass

    def set_export_settings(self, settings: Dict[str, Any]) -> None:
        self._applying_settings = True
        try:
            self._apply_export_settings(settings)
        finally:
            self._applying_settings = False

    def _apply_export_settings(self, settings: Dict[str, Any]) -> None:
        resolution = str(settings.get("resolution", "1920x1080") or "1920x1080")
        if self._resolution_combo.findText(resolution) < 0:
            self._resolution_combo.addItem(resolution)
        self._resolution_combo.setCurrentText(resolution)
        self._fps_spin.setValue(_safe_spin_value(settings.get("fps", 30), 30))
        preset_key = settings.get("preset")
        matched = False
        for label, key in self._render_preset_labels.items():
            if key == preset_key:
                self._render_preset_combo.setCurrentText(label)
                matched = True
                break
        if not matched:
            self._render_preset_combo.setCurrentText("Custom")
        style = settings.get("text_style")
        if isinstance(style, dict):
            self._text_edit.setText(style.get("text", ""))
            if style.get("preset") in TEXT_PRESETS:
                self._preset_combo.setCurrentText(style["preset"])
            if style.get("position") in POSITIONS:
                self._position_combo.setCurrentText(style["position"])
            self._start_spin.setValue(float(style.get("start_sec") or 0))
            self._end_spin.setValue(float(style.get("end_sec") or 0))
        if "speed" in settings:
            self._speed_slider.setValue(_safe_spin_value(_num_or(settings["speed"], 1.0) * 5, 5))
        if "volume" in settings:
            self._volume_slider.setValue(_safe_spin_value(_num_or(settings["volume"], 1.0) * 100, 100))
        # Partial settings dicts (e.g. the import path applies only
        # input_path/resolution/fps) must not wipe sections they do not
        # mention back to defaults; guard grade/chroma/proxy the same
        # way speed/volume above are guarded.
        if "grade" in settings:
            grade = normalize_grade(settings.get("grade"))
            for name, slider in (
                ("brightness", self._brightness_slider),
                ("contrast", self._contrast_slider),
                ("saturation", self._saturation_slider),
                ("vibrance", self._vibrance_slider),
                ("warmth", self._warmth_slider),
                ("tint", self._tint_slider),
            ):
                slider.setValue(int(round(getattr(grade, name) * 100)))
        if "chroma" in settings:
            chroma = normalize_chroma(settings.get("chroma"))
            self._chroma_enabled.setChecked(chroma.enabled)
            index = self._chroma_color_combo.findText(chroma.color)
            if index >= 0:
                self._chroma_color_combo.setCurrentIndex(index)
            self._chroma_similarity_slider.setValue(int(round(chroma.similarity * 100)))
            self._chroma_blend_slider.setValue(int(round(chroma.blend * 100)))
        if "lut_path" in settings:
            self._lut_path = settings.get("lut_path") or None
        if "subtitle_burn_in" in settings:
            self._subtitle_burn_in.setChecked(bool(settings.get("subtitle_burn_in")))
        # The encoder choice round-trips as settings["codec"] (see
        # current_settings). Guarded like lut_path above: partial dicts
        # (e.g. the import path) that omit it must not reset the combo.
        # Project load normalizes a missing codec to None first, so a
        # saved Auto still resets a previously used encoder.
        if "codec" in settings:
            codec = str(settings.get("codec") or "").strip()
            if not codec or codec == "Auto (render preset)":
                codec = "auto"
            if self._select_encoder_data(codec):
                pass
            elif self._select_encoder_data(codec.lower()):
                pass
            elif self._encoder_combo.findData(codec) >= 0:
                self._encoder_combo.setCurrentText(codec)
            else:
                # Legacy/unknown codec (e.g. hevc_nvenc from an old
                # project): keep it reachable as a temporary entry.
                self._encoder_combo.addItem(codec, codec)
                self._encoder_combo.setCurrentText(codec)
        if "proxy" in settings:
            proxy = normalize_proxy(settings.get("proxy"))
            self._proxy_enabled.setChecked(proxy.enabled)
            self._proxy_scale_slider.setValue(int(round(proxy.scale * 100)))
            if proxy.resolution in ("960x540", "1280x720", "640x360"):
                self._proxy_resolution_combo.setCurrentText(proxy.resolution)
        self._current_settings.update(settings)

    def current_settings(self) -> Dict[str, Any]:
        """Return all current export options for project serialization."""
        settings = dict(self._current_settings)
        settings["resolution"] = self._resolution_combo.currentText()
        settings["fps"] = self._fps_spin.value()
        settings["speed"] = self._speed_slider.value() / 5.0
        settings["volume"] = self._volume_slider.value() / 100.0
        settings["text_style"] = self._build_text_style()
        settings["grade"] = self.grade_settings()
        settings["lut_path"] = self._lut_path
        settings["chroma"] = self.chroma_settings()
        settings["proxy"] = self.proxy_settings()
        settings["subtitle_burn_in"] = self._subtitle_burn_in.isChecked()
        settings["preset"] = (
            self._render_preset_labels.get(self._render_preset_combo.currentText())
            or "custom"
        )
        encoder = self._encoder_combo.currentData()
        if encoder:
            settings["codec"] = str(encoder)
        else:
            # _current_settings may still hold a codec restored earlier;
            # an entry without a data token must not leak it onwards.
            settings.pop("codec", None)
        return settings

    def _apply_render_preset(self, label: str) -> None:
        preset = preset_to_export_settings(self._render_preset_labels.get(label))
        if preset is None:
            return
        resolution = preset.get("resolution")
        if resolution:
            if self._resolution_combo.findText(resolution) < 0:
                self._resolution_combo.addItem(resolution)
            self._resolution_combo.setCurrentText(resolution)
        fps = preset.get("fps")
        if fps:
            self._fps_spin.setValue(int(fps))

    def _apply_text_preset(self, name: str) -> None:
        position = TEXT_PRESETS.get(name, {}).get("position")
        if position in POSITIONS:
            self._position_combo.setCurrentText(position)

    def _build_text_style(self) -> Optional[Dict[str, Any]]:
        text = self._text_edit.text().strip()
        if not text:
            return None
        return style_from_preset(
            self._preset_combo.currentText(),
            text,
            position=self._position_combo.currentText(),
            start_sec=self._start_spin.value(),
            end_sec=self._end_spin.value(),
        ).to_dict()

    def grade_settings(self) -> Dict[str, Any]:
        """Return normalized color-grading values."""
        return normalize_grade(
            {
                "brightness": self._brightness_slider.value() / 100.0,
                "contrast": self._contrast_slider.value() / 100.0,
                "saturation": self._saturation_slider.value() / 100.0,
                "vibrance": self._vibrance_slider.value() / 100.0,
                "warmth": self._warmth_slider.value() / 100.0,
                "tint": self._tint_slider.value() / 100.0,
            }
        ).to_dict()

    def chroma_settings(self) -> Dict[str, Any]:
        """Return normalized chroma-key values."""
        return normalize_chroma(
            {
                "enabled": self._chroma_enabled.isChecked(),
                "color": self._chroma_color_combo.currentText(),
                "similarity": self._chroma_similarity_slider.value() / 100.0,
                "blend": self._chroma_blend_slider.value() / 100.0,
            }
        ).to_dict()

    def proxy_settings(self) -> Dict[str, Any]:
        """Return normalized proxy-editing values."""
        return normalize_proxy(
            {
                "enabled": self._proxy_enabled.isChecked(),
                "scale": self._proxy_scale_slider.value() / 100.0,
                "resolution": self._proxy_resolution_combo.currentText(),
                "folder": "proxies",
            }
        ).to_dict()

    def _apply_chroma_preset(self, name: str) -> None:
        preset = CHROMA_PRESETS.get(name)
        if preset is None:
            return
        color = str(preset.get("color", "green"))
        index = self._chroma_color_combo.findText(color)
        if index >= 0:
            self._chroma_color_combo.setCurrentIndex(index)
        self._chroma_similarity_slider.setValue(
            int(float(preset.get("similarity", 0.2)) * 100)
        )
        self._chroma_blend_slider.setValue(
            int(float(preset.get("blend", 0.05)) * 100)
        )

    def _request_proxy(self) -> None:
        source = self._current_settings.get("input_path")
        if not source and self._sequence_provider is not None:
            # Fall back to the first timeline clip when no single source is set.
            try:
                sequence = self._sequence_provider() or {}
                clips = sequence.get("clips") or []
                if clips and clips[0].get("path"):
                    source = clips[0].get("path")
            except Exception:
                source = None
        if not source:
            QMessageBox.warning(self, "Proxy Error", "No media file loaded.")
            return
        self.proxy_requested.emit(str(source))

    def _start_export(self) -> None:
        """Validate settings and start a background export with all controls."""
        if self._is_exporting:
            return
        if not EXPORT_GUARD.acquire():
            QMessageBox.warning(
                self,
                "Export Busy",
                "Another export is already running. Wait for it to finish.",
            )
            return

        settings = self.current_settings()
        sequence = (
            self._sequence_provider() if self._sequence_provider is not None else None
        )
        has_timeline = bool(sequence and sequence.get("clips"))
        proxy_settings = settings.get("proxy")
        if self._proxy_manager is not None and proxy_settings is not None:
            self._proxy_manager.set_settings(proxy_settings)
        if not settings.get("input_path") and not has_timeline:
            EXPORT_GUARD.release()
            QMessageBox.warning(self, "Export Error", "No media file loaded.")
            return
        if not settings.get("output_path"):
            from src.ui.dialogs import show_export_dialog
            source_path = settings.get("input_path") or next(
                (
                    item.get("path")
                    for item in sequence.get("clips", [])
                    if item.get("path")
                ),
                "",
            )
            result = show_export_dialog(Path(source_path), parent=self)
            if not result:
                EXPORT_GUARD.release()
                return
            settings = merge_export_settings(settings, result)
            self._current_settings.update(settings)

        if self._ffmpeg_manager is not None:
            error = self._ffmpeg_manager.validate()
            if error:
                EXPORT_GUARD.release()
                QMessageBox.critical(self, "Export Error", error)
                self.export_completed.emit(False, error)
                return
            ffmpeg_bin = self._ffmpeg_manager.resolve("ffmpeg") or "ffmpeg"
            config = self._ffmpeg_manager.as_config()
        else:
            ffmpeg_bin = settings.get("ffmpeg_path", "ffmpeg")
            config = None

        self._is_exporting = True
        self._export_btn.setEnabled(False)
        self._cancel_btn.setEnabled(True)
        self._progress_frame.setVisible(True)
        self._progress_bar.setValue(0)
        self._progress_label.setText("Export Status: starting")
        self._status_label.setText("")
        self._output_label.setText(f"Output: {settings['output_path']}")
        self._error_details.clear()
        self._error_details.setVisible(False)
        self._open_folder_btn.setVisible(False)
        self.export_started.emit()

        try:
            if self._proxy_manager is not None:
                if has_timeline and sequence is not None:
                    for clip in sequence.get("clips", []):
                        clip_path = clip.get("path")
                        if clip_path:
                            clip["path"] = str(self._proxy_manager.resolve(clip_path))
                elif settings.get("input_path"):
                    settings["input_path"] = str(
                        self._proxy_manager.resolve(settings["input_path"])
                    )
            range_in_ms = settings.get("range_in_ms")
            if range_in_ms is None and sequence is not None:
                range_in_ms = sequence.get("range_in_ms")
            range_out_ms = settings.get("range_out_ms")
            if range_out_ms is None and sequence is not None:
                range_out_ms = sequence.get("range_out_ms")
            try:
                range_in_ms = int(range_in_ms) if range_in_ms is not None else None
                range_out_ms = (
                    int(range_out_ms) if range_out_ms is not None else None
                )
            except (TypeError, ValueError):
                range_in_ms = range_out_ms = None
            if (
                range_in_ms is None
                or range_out_ms is None
                or range_out_ms <= range_in_ms
            ):
                range_in_ms = range_out_ms = None
            if has_timeline:
                ffprobe_bin = (
                    self._ffmpeg_manager.resolve("ffprobe")
                    if self._ffmpeg_manager is not None
                    else "ffprobe"
                ) or "ffprobe"
                renderer = SequenceRenderer(ffmpeg_bin, ffprobe_bin)
                resolution, fps = sequence_render_geometry(settings, sequence)
                export_options = export_kwargs(settings)
                if (
                    sequence.get("subtitles")
                    and settings.get("subtitle_burn_in", True)
                ):
                    export_options["subtitle_cues"] = sequence["subtitles"]
                self._export_thread = SequenceRenderWorker(
                    renderer,
                    sequence["clips"],
                    settings["output_path"],
                    fps=fps,
                    resolution=resolution,
                    transitions=sequence.get("transitions"),
                    muted_tracks=sequence.get("muted_tracks"),
                    hidden_tracks=sequence.get("hidden_tracks"),
                    solo_tracks=sequence.get("solo_tracks"),
                    track_types=sequence.get("track_types"),
                    defaults=export_kwargs(settings),
                    options=export_options,
                    range_in_ms=range_in_ms,
                    range_out_ms=range_out_ms,
                )
                self._progress_label.setText(
                    f"Export Status: rendering sequence ({resolution} @ {fps}fps)"
                )
            else:
                if range_in_ms is not None and "start_sec" not in settings:
                    settings["start_sec"] = range_in_ms / 1000.0
                    settings["duration_sec"] = (range_out_ms - range_in_ms) / 1000.0
                exporter = FFmpegExporter(ffmpeg_bin, config=config)
                self._export_thread = ExportWorkerThread(
                    exporter,
                    settings["input_path"],
                    settings["output_path"],
                    options=export_kwargs(settings),
                )
            self._export_thread.finished_export.connect(self._on_export_finished)
            self._export_thread.progress.connect(self.update_progress)
            self._export_thread.status.connect(self._status_label.setText)
            self._export_thread.finished.connect(self._clear_export_thread)
            self._export_thread.start()
        except Exception:
            # Never leave the shared guard / busy flag stuck if setup fails.
            self._is_exporting = False
            EXPORT_GUARD.release()
            self._export_thread = None
            self._export_btn.setEnabled(True)
            self._cancel_btn.setEnabled(False)
            raise

    def cancel_export(self) -> None:
        """Request cancellation of the running export."""
        if self._export_thread is not None:
            self._cancel_btn.setEnabled(False)
            self._export_thread.cancel()

    def shutdown(self) -> None:
        """Cancel a running export and wait for the worker to stop.

        Every wait is bounded (at most 3 s) so closing the window never
        hangs on a stuck worker: the FFmpeg runner kills its child with
        bounded waits, so a cancelled worker normally notices at once;
        ``terminate()`` is only a last resort before giving up.
        """
        thread = self._export_thread
        if thread is None:
            return
        thread.cancel()
        if not thread.wait(3000):
            thread.terminate()
            thread.wait(1000)

    def _clear_export_thread(self) -> None:
        """Drop the worker reference once the thread has really finished."""
        self._export_thread = None
        # Idempotent cleanup on every completion/failure/cancellation path.
        self._is_exporting = False
        EXPORT_GUARD.release()

    def _open_output_folder(self) -> None:
        """Reveal the rendered file in the system file browser."""
        output = str(self._current_settings.get("output_path") or "")
        folder = Path(output).parent if output else Path.home()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _on_export_finished(
        self, success: bool, message: str, cancelled: bool = False
    ) -> None:
        self._is_exporting = False
        EXPORT_GUARD.release()
        self._export_btn.setEnabled(True)
        self._cancel_btn.setEnabled(False)
        self._progress_bar.setValue(100 if success else self._progress_bar.value())
        if success:
            status_text = "Export Status: complete"
        elif cancelled:
            # A user-requested cancel is not a failure: say so plainly
            # and do not raise the failure dialog.
            status_text = "Export Status: cancelled"
        else:
            status_text = "Export Status: failed"
        self._progress_label.setText(status_text)
        self.export_completed.emit(success, message)
        if success:
            self._open_folder_btn.setVisible(True)
            # Non-modal on purpose: a modal info box swallows main-window
            # close requests, leaving the app apparently unresponsive to
            # quit until OK is clicked. A modeless complete notice keeps
            # quit working; the failure dialog below stays modal.
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Information)
            box.setWindowTitle("Export Complete")
            box.setText(f"{message}\n\nOutput: {self._output_label.text()}")
            box.setModal(False)
            box.finished.connect(
                lambda *_args: setattr(self, "_export_complete_box", None)
            )
            self._export_complete_box = box
            box.show()
        elif cancelled:
            self._error_details.setVisible(False)
        else:
            self._error_details.setPlainText(message)
            self._error_details.setVisible(True)
            QMessageBox.critical(self, "Export Failed", message)

    def update_progress(self, progress: float) -> None:
        if self._is_exporting:
            self._progress_bar.setValue(int(max(0, min(100, progress))))
            self._progress_label.setText(f"Export Status: {int(progress)}%")
