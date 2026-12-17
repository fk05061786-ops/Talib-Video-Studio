"""Dialogs for Talib Video Studio.

Provides media import and export configuration dialogs used by MainWindow.
"""

from __future__ import annotations

import os
import shutil
import threading
from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import (
    QDialog,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QFileDialog,
    QMessageBox,
    QFormLayout,
    QComboBox,
    QSpinBox,
    QFrame,
)
from PySide6.QtCore import Qt, QRegularExpression, Signal
from PySide6.QtGui import QRegularExpressionValidator

from src.core.ffmpeg_capabilities import (
    ENCODER_CHOICES,
    H264_HW_ENCODERS,
    hardware_status,
    human_status_from_works,
)
from src.core.render_presets import preset_choices, preset_to_export_settings


def _set_combo_item_enabled(combo: QComboBox, index: int, enabled: bool) -> None:
    """Enable/disable one combo entry (QComboBox has no per-item API)."""
    model = combo.model()
    item = model.item(index) if hasattr(model, "item") else None
    if item is not None:
        item.setEnabled(enabled)


SUPPORTED_EXTENSIONS = frozenset({".mp4", ".mov", ".mkv", ".avi", ".webm"})


def _is_supported_path(path: Path) -> bool:
    """Return True if *path* has a supported video extension."""
    return path.suffix.lower() in SUPPORTED_EXTENSIONS


# ------------------------------------------------------------------
# ImportMediaDialog
# ------------------------------------------------------------------


class ImportMediaDialog(QDialog):
    """Dialog for importing a media file.

    Lets the user browse for or type/paste a video file path.  Validates
    that the selected path exists, is a file, and has a supported
    extension before accepting.

    Returns
    -------
    selected_file: Path | None
        The Path the user chose, or ``None`` if cancelled.
    """

    def __init__(self, parent: Optional[QDialog] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Import Media")
        self.resize(400, 120)

        # ------------------------------------------------------------------
        # UI
        # ------------------------------------------------------------------
        layout = QVBoxLayout(self)

        # Path display + browse
        path_layout = QHBoxLayout()
        self._path_edit = QLineEdit()
        self._path_edit.setPlaceholderText("Select or paste a video file path...")
        self._path_edit.setValidator(
            QRegularExpressionValidator(
                QRegularExpression(r".*"), self._path_edit
            )
        )
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse)

        path_layout.addWidget(self._path_edit, 1)
        path_layout.addWidget(browse_btn)
        layout.addLayout(path_layout)

        # Buttons
        btn_layout = QHBoxLayout()
        self.btn_ok = QPushButton("Open")
        self.btn_ok.clicked.connect(self._accept_if_valid)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self.reject)
        btn_layout.addStretch(1)
        btn_layout.addWidget(self.btn_ok)
        btn_layout.addWidget(self.btn_cancel)
        layout.addLayout(btn_layout)

    # ------------------------------------------------------------------
    # API
    # ------------------------------------------------------------------

    def selected_file(self) -> Optional[Path]:
        """Return the path the user chose, or ``None`` if cancelled."""
        path_text = self._path_edit.text().strip()
        if not path_text:
            return None
        p = Path(path_text).resolve()
        if p.exists() and p.is_file() and _is_supported_path(p):
            return p
        return None

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _browse(self) -> None:
        """Open a file dialog and fill the path edit."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Video File",
            "",
            "Video Files (*.mp4 *.mov *.mkv *.avi *.webm);;All Files (*)",
        )
        if path:
            self._path_edit.setText(path)

    def _accept_if_valid(self) -> None:
        """Validate the path and accept or show a warning."""
        p = self.selected_file()
        if p is None:
            QMessageBox.warning(
                self,
                "Invalid path",
                "Please select a valid video file with a supported extension "
                "(mp4, mov, mkv, avi, webm).",
            )
        else:
            self.accept()


# ------------------------------------------------------------------
# ExportSettingsDialog
# ------------------------------------------------------------------


class ExportSettingsDialog(QDialog):
    """Dialog for configuring export settings.

    Parameters
    ----------
    input_path: Path
        The source media file to export.
    trim_range_ms: tuple[int, int] | None, optional
        (trim_in_ms, trim_out_ms) if a trim has been set, otherwise ``None``.
    parent: QWidget | None, optional
        Parent widget.
    """

    _encoders_found = Signal(dict)

    def __init__(
        self,
        input_path: Path,
        trim_range_ms: Optional[tuple[int, int]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export Video")
        self.resize(420, 280)

        # ------------------------------------------------------------------
        # UI
        # ------------------------------------------------------------------
        layout = QVBoxLayout(self)

        # Input path read-only display
        self._input_path = input_path
        self._trim_range_ms = trim_range_ms
        path_label = QLabel(f"Input: {input_path.name}")
        path_label.setWordWrap(True)
        layout.addWidget(path_label)

        # Output path
        out_layout = QHBoxLayout()
        self._output_edit = QLineEdit()
        self._output_edit.setPlaceholderText("Output path (optional)")
        # Default: <stem>_exported.mp4 in same directory
        default_out = input_path.parent / f"{input_path.stem}_exported.mp4"
        self._output_edit.setText(str(default_out))
        out_btn = QPushButton("Browse...")
        out_btn.clicked.connect(self._browse_output)
        out_layout.addWidget(self._output_edit, 1)
        out_layout.addWidget(out_btn)
        layout.addLayout(out_layout)

        # Render preset
        self._preset_labels = preset_choices()
        self._render_preset_combo = QComboBox()
        self._render_preset_combo.addItems(list(self._preset_labels))
        self._render_preset_combo.currentTextChanged.connect(
            self._apply_render_preset
        )
        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Render preset:"))
        preset_row.addWidget(self._render_preset_combo, 1)
        layout.addLayout(preset_row)

        # Resolution
        res_layout = QHBoxLayout()
        self._resolution_combo = QComboBox()
        self._resolution_combo.addItems(
            ["1920x1080", "1280x720", "1080x1920"]
        )
        # Select the one matching the input if sensible
        res_layout.addWidget(QLabel("Resolution:"))
        res_layout.addWidget(self._resolution_combo, 1)
        layout.addLayout(res_layout)

        # FPS
        fps_layout = QHBoxLayout()
        self._fps_spin = QSpinBox()
        self._fps_spin.setRange(15, 60)
        self._fps_spin.setValue(30)
        fps_layout.addWidget(QLabel("FPS:"))
        fps_layout.addWidget(self._fps_spin, 1)
        layout.addLayout(fps_layout)

        # Video encoder (Auto = verified GPU when available, else libx264;
        # detection is a real test encode on a background thread)
        encoder_layout = QHBoxLayout()
        self._encoder_combo = QComboBox()
        self._encoder_combo.setObjectName("encoder-combo")
        for label, token in ENCODER_CHOICES:
            self._encoder_combo.addItem(label, token)
        self._encoders_found.connect(self._apply_encoders)
        encoder_layout.addWidget(QLabel("Video Encoder:"))
        encoder_layout.addWidget(self._encoder_combo, 1)
        layout.addLayout(encoder_layout)

        self._encoder_status_label = QLabel("Detecting hardware encoders...")
        self._encoder_status_label.setObjectName("encoder-status-label")
        layout.addWidget(self._encoder_status_label)
        binary = shutil.which("ffmpeg") or "ffmpeg"
        threading.Thread(
            target=self._probe_encoders, args=(binary,), daemon=True
        ).start()

        # Trim range summary
        if trim_range_ms:
            tin, tout = trim_range_ms
            trim_text = f"Trim: {tin}ms – {tout}ms"
        else:
            trim_text = "No trim"
        self._trim_label = QLabel(trim_text)
        self._trim_label.setWordWrap(True)
        layout.addWidget(self._trim_label)

        # Buttons
        btn_layout = QHBoxLayout()
        self.btn_ok = QPushButton("Export")
        self.btn_ok.clicked.connect(self._accept)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self.reject)
        btn_layout.addStretch(1)
        btn_layout.addWidget(self.btn_ok)
        btn_layout.addWidget(self.btn_cancel)
        layout.addLayout(btn_layout)

    # ------------------------------------------------------------------
    # API
    # ------------------------------------------------------------------

    def export_settings(self) -> dict:
        """Return the configured export settings dict.

        Returns
        -------
        dict
            ``{"output_path": Path, "resolution": str, "fps": int,
            "trim_range_ms": tuple[int, int] | None}``.
        """
        preset = preset_to_export_settings(
            self._preset_labels.get(self._render_preset_combo.currentText())
        )
        container = str((preset or {}).get("container") or "mp4")
        out_path = Path(self._output_edit.text().strip() or str(
            self._input_path.parent / f"{self._input_path.stem}_exported"
        ))
        if not out_path.suffix:
            out_path = out_path.with_suffix(f".{container}")
        settings = {
            "output_path": out_path,
            "resolution": self._resolution_combo.currentText(),
            "fps": self._fps_spin.value(),
            "trim_range_ms": self._trim_range_ms,
        }
        settings["preset"] = preset["preset"] if preset else "custom"
        if preset:
            for key in (
                "video_bitrate", "audio_bitrate", "codec", "audio_codec",
                "crf", "encoder_preset", "container", "pixel_format",
                "audio_only",
            ):
                if key in preset:
                    settings[key] = preset[key]
        # The dialog's own encoder choice wins over the preset's codec.
        encoder = self._encoder_combo.currentData()
        settings["codec"] = str(encoder) if encoder else "auto"
        return settings

    def _probe_encoders(self, binary: str) -> None:
        try:
            works = hardware_status(binary)
        except Exception:  # pragma: no cover - defensive, ffmpeg may be absent
            works = {name: False for name in H264_HW_ENCODERS}
        self._encoders_found.emit(works)

    def _apply_encoders(self, works) -> None:
        """Enable verified GPU entries and show the detected status."""
        combo = self._encoder_combo
        if isinstance(works, dict):
            works_map = {str(k): bool(v) for k, v in works.items()}
        else:
            works_map = {str(name): True for name in (works or [])}
        current_data = combo.currentData()
        combo.blockSignals(True)
        for index in range(combo.count()):
            data = combo.itemData(index)
            if data in H264_HW_ENCODERS:
                _set_combo_item_enabled(
                    combo, index, bool(works_map.get(str(data)))
                )
        if current_data is not None:
            restored = combo.findData(current_data)
            if restored >= 0:
                combo.setCurrentIndex(restored)
        self._encoder_status_label.setText(
            human_status_from_works(works_map)
        )
        combo.blockSignals(False)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _apply_render_preset(self, label: str) -> None:
        settings = preset_to_export_settings(self._preset_labels.get(label))
        if settings is None:
            return
        resolution = settings.get("resolution")
        if resolution:
            if self._resolution_combo.findText(resolution) < 0:
                self._resolution_combo.addItem(resolution)
            self._resolution_combo.setCurrentText(resolution)
        fps = settings.get("fps")
        if fps:
            self._fps_spin.setValue(int(fps))
        container = str(settings.get("container") or "mp4")
        current = Path(self._output_edit.text().strip())
        if current.suffix.lower() in ("", ".mp4", ".m4a"):
            self._output_edit.setText(str(current.with_suffix(f".{container}")))

    def _browse_output(self) -> None:
        """Open a save dialog for the output path."""
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Video As",
            self._output_edit.text(),
            "MP4 Files (*.mp4);;All Files (*)",
        )
        if path:
            self._output_edit.setText(path)

    def _accept(self) -> None:
        """Validate and accept the dialog."""
        # Basic validation: output path must be writable location
        out = self._output_edit.text().strip()
        if not out:
            QMessageBox.warning(self, "Missing output", "Please specify an output path.")
            return
        self.accept()


# ------------------------------------------------------------------
# FFmpegSettingsDialog
# ------------------------------------------------------------------


class FFmpegSettingsDialog(QDialog):
    """Configure and verify the ffmpeg/ffprobe executables."""

    def __init__(self, manager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._manager = manager
        self.setWindowTitle("Configure FFmpeg")
        self.resize(560, 260)

        layout = QVBoxLayout(self)
        info = QLabel(
            "FFmpeg is required for export. Paths may point to system binaries, "
            "bundled binaries, or a PyInstaller bundle."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        ffmpeg_path, ffprobe_path = manager.configured_paths()
        self._ffmpeg_edit = QLineEdit(ffmpeg_path or "")
        self._ffmpeg_edit.setPlaceholderText("Path to ffmpeg / ffmpeg.exe")
        self._ffprobe_edit = QLineEdit(ffprobe_path or "")
        self._ffprobe_edit.setPlaceholderText("Path to ffprobe / ffprobe.exe")
        layout.addLayout(self._path_row("ffmpeg", self._ffmpeg_edit, self._browse_ffmpeg))
        layout.addLayout(self._path_row("ffprobe", self._ffprobe_edit, self._browse_ffprobe))

        self._status = QLabel(manager.status_text())
        self._status.setWordWrap(True)
        self._status.setObjectName("ffmpeg-status")
        layout.addWidget(self._status)

        buttons = QHBoxLayout()
        detect_btn = QPushButton("Verify")
        detect_btn.clicked.connect(self._verify)
        save_btn = QPushButton("Save")
        save_btn.setObjectName("primary-action")
        save_btn.clicked.connect(self._save)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(detect_btn)
        buttons.addStretch(1)
        buttons.addWidget(save_btn)
        buttons.addWidget(cancel_btn)
        layout.addLayout(buttons)

    @staticmethod
    def _path_row(label: str, edit: QLineEdit, browse) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(QLabel(f"{label}:"), 0)
        row.addWidget(edit, 1)
        button = QPushButton("Browse...")
        button.clicked.connect(browse)
        row.addWidget(button)
        return row

    def _browse(self, edit: QLineEdit) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select executable", "", "Executables (*);;All Files (*)"
        )
        if path:
            edit.setText(path)

    def _browse_ffmpeg(self) -> None:
        self._browse(self._ffmpeg_edit)

    def _browse_ffprobe(self) -> None:
        self._browse(self._ffprobe_edit)

    def _candidate_paths(self) -> tuple[Optional[str], Optional[str]]:
        return (
            self._ffmpeg_edit.text().strip() or None,
            self._ffprobe_edit.text().strip() or None,
        )

    def _verify(self) -> None:
        ffmpeg_path, ffprobe_path = self._candidate_paths()
        status = self._manager.probe_candidates(ffmpeg_path, ffprobe_path)
        self._status.setText(status.summary())

    def _save(self) -> None:
        ffmpeg_path, ffprobe_path = self._candidate_paths()
        try:
            status = self._manager.configure(ffmpeg_path, ffprobe_path, persist=True)
        except OSError as exc:
            QMessageBox.warning(
                self, "Settings Error", f"Could not save FFmpeg settings: {exc}"
            )
            return
        self._status.setText(status.summary())
        if not status.ok:
            QMessageBox.warning(
                self,
                "FFmpeg Verification Failed",
                "Settings were saved, but export will fail until both binaries "
                "are valid:\n\n" + "\n".join(status.errors),
            )
        self.accept()


def show_ffmpeg_settings(manager, parent=None) -> bool:
    """Show the FFmpeg settings dialog; return True when settings were saved."""
    dialog = FFmpegSettingsDialog(manager, parent)
    return bool(dialog.exec())


class ClipPropertiesDialog(QDialog):
    """Read-only properties for one media-bin clip (Step 5).

    Values come from the saved MediaClip dict only — no re-probing.
    Missing files are shown in danger red so offline clips stand out.
    """

    def __init__(self, clip: dict, proxy_path=None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Clip Properties")
        self.setObjectName("clip_properties_dialog")
        layout = QVBoxLayout(self)
        form = QFormLayout()

        def row(label):
            value = QLabel()
            value.setWordWrap(True)
            form.addRow(label, value)
            return value

        self._name_label = row("Name")
        self._display_label = row("Display name")
        self.path_label = row("Path")
        self.status_label = row("Status")
        self._duration_label = row("Duration")
        self._resolution_label = row("Resolution")
        self._fps_label = row("FPS")
        self._format_label = row("Format")
        self._size_label = row("Size")
        self._imported_label = row("Imported")
        self._proxy_label = row("Proxy")

        path = str(clip.get("path", ""))
        exists = bool(path) and Path(path).is_file()
        self._name_label.setText(str(clip.get("name", "")))
        self._display_label.setText(str(clip.get("display_name", "") or "—"))
        self.path_label.setText(path or "—")
        if exists:
            self.status_label.setText("Found")
        else:
            self.path_label.setText(
                f"{path} (Not found)" if path else "Not found"
            )
            for danger_label in (self.path_label, self.status_label):
                danger_label.setProperty("dangerText", True)
                danger_label.style().unpolish(danger_label)
                danger_label.style().polish(danger_label)
            self.status_label.setText("Missing — file not found")
        duration = float(clip.get("duration", 0) or 0)
        self._duration_label.setText(f"{duration:.2f}s")
        self._resolution_label.setText(str(clip.get("resolution", "") or "—"))
        fps = float(clip.get("fps", 0) or 0)
        self._fps_label.setText(str(int(fps)) if fps == int(fps) else f"{fps:g}")
        self._format_label.setText(str(clip.get("format", "") or "—"))
        size = float(clip.get("size", 0) or 0)
        self._size_label.setText(f"{size / (1024 * 1024):.2f} MB")
        imported = clip.get("imported_at")
        self._imported_label.setText(str(imported) if imported else "—")
        self._proxy_label.setText(str(proxy_path) if proxy_path else "Not generated")

        layout.addLayout(form)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)


# ------------------------------------------------------------------
# Convenience shim so MainWindow can call dialogs inline
# ------------------------------------------------------------------


def _media_file_filter() -> str:
    exts = " ".join(sorted(SUPPORTED_EXTENSIONS))
    return f"Video Files ({exts});;All Files (*)"


def show_import_files_dialog(parent=None) -> list[Path]:
    """Multi-select file picker; returns chosen paths (empty on cancel)."""
    files, _ = QFileDialog.getOpenFileNames(
        parent, "Import Media", "", _media_file_filter()
    )
    return [Path(f) for f in files]


def _collect_folder_media(root: Path) -> list[Path]:
    """Supported media files under *root* (sorted); hidden/junk skipped."""
    root = Path(root)
    found = []
    for candidate in root.rglob("*"):
        if not candidate.is_file():
            continue
        if candidate.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        try:
            rel = candidate.relative_to(root)
        except ValueError:
            continue
        if any(part.startswith(".") for part in rel.parts):
            continue
        found.append(candidate)
    return sorted(found)


def show_import_folder_dialog(parent=None) -> list[Path]:
    """Folder picker -> supported media files inside it (sorted)."""
    folder = QFileDialog.getExistingDirectory(parent, "Import Folder", "")
    if not folder:
        return []
    return _collect_folder_media(Path(folder))


def show_import_dialog(parent=None) -> Optional[Path]:
    """Show ``ImportMediaDialog`` and return the chosen path or ``None``."""
    d = ImportMediaDialog(parent)
    if d.exec():
        return d.selected_file()
    return None


def show_export_dialog(
    input_path: Path,
    trim_range_ms: Optional[tuple[int, int]] = None,
    parent=None,
) -> Optional[dict]:
    """Show ``ExportSettingsDialog`` and return the settings dict or ``None``."""
    d = ExportSettingsDialog(input_path, trim_range_ms, parent)
    if d.exec():
        return d.export_settings()
    return None