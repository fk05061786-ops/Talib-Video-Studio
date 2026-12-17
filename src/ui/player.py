"""VideoPlayerWidget for Talib Video Studio.

A QWidget-based media player with playback controls, timeline, and trim functionality.
Uses PySide6's QMediaPlayer/QVideoWidget for video playback.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, Tuple

from PySide6.QtCore import (
    Qt,
    Signal,
    QTimer,
    QUrl,
    QTime,
    QPointF,
    QEvent,
)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLineEdit,
    QSlider,
    QLabel,
    QFrame,
    QSizePolicy,
    QComboBox,
)

from src.core.timeline_ops import frame_from_ms, ms_from_frame
from src.core.timecode import format_timecode, parse_timecode, shuttle_rate_after
from src.ui.icons import set_theme_icon
from src.ui.preview_engine import FrameDisplayWidget


class VideoPlayerWidget(QWidget):
    """Video player widget with playback controls, timeline, and trim functionality.

    Parameters
    ----------
    parent: QWidget | None, optional
        Parent widget.
    """

    #: Emitted when the user sets or clears the trim (export range).
    #: Project restore via :meth:`set_trim_range` does not emit this.
    trim_changed = Signal(int, int)
    #: User-facing status text (e.g. invalid typed timecode).
    message_requested = Signal(str)
    #: Preview resolution label changed (Full/Half/Quarter).
    preview_mode_changed = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._media_player: Optional[QMediaPlayer] = None
        self._video_widget: Optional[QVideoWidget] = None
        self._setup_ui()
        self._setup_player()
        self._setup_signals()
        self._trim_in = 0
        self._trim_out = 0
        # NOTE: _trim_status is the QLabel built in _setup_ui(); do not
        # overwrite it here (that left the attribute pointing at a str,
        # and Set In/Set Out crashed in _update_trim_status).
        self._media_path: Optional[Path] = None
        self._is_playing = False
        self._preview_engine = None
        self._preview_active = False
        self._preview_position_ms = 0
        self._preview_fps = 30.0
        self._shuttle_rate = 0.0
        self._shuttle_timer = QTimer(self)
        self._shuttle_timer.timeout.connect(self._shuttle_tick)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        """Build the player UI layout.

        Structure:
          - Top: Play/Pause/Stop buttons
          - Middle: Video widget + timeline slider
          - Bottom: Time labels + trim controls
        """
        # Main layout
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(4)

        # Top controls
        # Top controls: compact stacked rows so the transport, timecode and
        # options stay fully visible in a narrow Program Monitor (the
        # default workspace gives it ~304px, where one row cannot fit).
        # Widgets, texts and objectNames are unchanged; only their rows are.
        top_controls = QVBoxLayout()
        top_controls.setContentsMargins(3, 2, 3, 2)
        top_controls.setSpacing(2)
        transport_row = QHBoxLayout()
        transport_row.setContentsMargins(0, 0, 0, 0)
        transport_row.setSpacing(3)
        readout_row = QHBoxLayout()
        readout_row.setContentsMargins(0, 0, 0, 0)
        readout_row.setSpacing(3)
        options_row = QHBoxLayout()
        options_row.setContentsMargins(0, 0, 0, 0)
        options_row.setSpacing(3)
        self.play_btn = QPushButton("Play")
        self.play_btn.setObjectName("play_btn")
        set_theme_icon(self.play_btn, "play")
        self.play_btn.clicked.connect(self._toggle_play)

        self.pause_btn = QPushButton("Pause")
        self.pause_btn.setObjectName("pause_btn")
        set_theme_icon(self.pause_btn, "pause")
        self.pause_btn.clicked.connect(self._toggle_pause)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("stop_btn")
        set_theme_icon(self.stop_btn, "stop")
        self.stop_btn.clicked.connect(self._stop)

        self.goto_start_btn = QPushButton("|◀")
        self.goto_start_btn.setObjectName("goto_start_btn")
        self.goto_start_btn.setToolTip("Go to start (Home)")
        self.goto_start_btn.clicked.connect(self.goto_start)
        self.prev_frame_btn = QPushButton("◀|")
        self.prev_frame_btn.setObjectName("prev_frame_btn")
        self.prev_frame_btn.setToolTip("Previous frame")
        self.prev_frame_btn.clicked.connect(lambda: self._step_frame(-1))
        self.next_frame_btn = QPushButton("|▶")
        self.next_frame_btn.setObjectName("next_frame_btn")
        self.next_frame_btn.setToolTip("Next frame")
        self.next_frame_btn.clicked.connect(lambda: self._step_frame(1))
        self.goto_end_btn = QPushButton("▶|")
        self.goto_end_btn.setObjectName("goto_end_btn")
        self.goto_end_btn.setToolTip("Go to end (End)")
        self.goto_end_btn.clicked.connect(self.goto_end)
        self.fullscreen_btn = QPushButton("Fullscreen")
        self.fullscreen_btn.setObjectName("fullscreen_btn")
        set_theme_icon(self.fullscreen_btn, "fullscreen")
        self.fullscreen_btn.setToolTip("Toggle fullscreen monitor")
        self.fullscreen_btn.setCheckable(True)
        self.fullscreen_btn.setMinimumWidth(96)
        self.fullscreen_btn.toggled.connect(self._toggle_fullscreen)

        for button in (
            self.goto_start_btn,
            self.prev_frame_btn,
            self.play_btn,
            self.pause_btn,
            self.stop_btn,
            self.next_frame_btn,
            self.goto_end_btn,
        ):
            button.setFixedHeight(26)
            transport_row.addWidget(button)
        transport_row.addStretch()
        self.monitor_timecode = QLabel("00:00:00:00")
        self.monitor_timecode.setObjectName("timecode-display")
        self.monitor_timecode.setToolTip("Program Monitor timecode")
        readout_row.addWidget(self.monitor_timecode)
        self._timecode_entry = QLineEdit("00:00:00:00")
        self._timecode_entry.setObjectName("timecode-entry")
        self._timecode_entry.setToolTip(
            "Type a timecode (HH:MM:SS:FF) or seconds, then Enter to seek"
        )
        self._timecode_entry.setFixedWidth(84)
        self._timecode_entry.editingFinished.connect(self._on_timecode_entry)
        readout_row.addWidget(self._timecode_entry)
        readout_row.addStretch()
        self.preview_mode_combo = QComboBox()
        self.preview_mode_combo.setObjectName("preview_mode")
        self.preview_mode_combo.addItems(["Full", "Half", "Quarter"])
        self.preview_mode_combo.setFixedWidth(72)
        self.preview_mode_combo.setToolTip("Preview resolution")
        self.preview_mode_combo.currentTextChanged.connect(
            self.preview_mode_changed.emit
        )
        options_row.addWidget(self.preview_mode_combo)
        options_row.addStretch()
        options_row.addWidget(self.fullscreen_btn)
        top_controls.addLayout(transport_row)
        top_controls.addLayout(readout_row)
        top_controls.addLayout(options_row)
        for button in (self.play_btn, self.pause_btn, self.stop_btn):
            button.setToolTip(button.text())
        # Premium Phase 3: elevated transport-bar chrome (additive
        # container only; widget order/texts/names unchanged).
        top_bar = QFrame()
        top_bar.setObjectName("monitor-transport-bar")
        top_bar.setLayout(top_controls)
        main_layout.addWidget(top_bar)

        # Middle: video canvas centered in the viewport, scrubber
        # full-width directly underneath it (Premiere style).
        middle_layout = QVBoxLayout()
        middle_layout.setContentsMargins(0, 0, 0, 0)
        middle_layout.setSpacing(4)
        self._video_widget = QVideoWidget()
        self._video_widget.setObjectName("video_widget")
        self._video_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        middle_layout.addWidget(self._video_widget, 1)

        self._preview_widget = FrameDisplayWidget()
        self._preview_widget.setVisible(False)
        middle_layout.addWidget(self._preview_widget, 1)

        self._timeline_slider = QSlider(Qt.Horizontal)
        self._timeline_slider.setObjectName("timeline_slider")
        self._timeline_slider.setRange(0, 0)
        self._timeline_slider.setValue(0)
        self._timeline_slider.setTickPosition(QSlider.TicksBelow)
        self._timeline_slider.setTickInterval(10)
        middle_layout.addWidget(self._timeline_slider)
        main_layout.addLayout(middle_layout, 1)

        # Bottom: Time labels + trim controls
        bottom_layout = QHBoxLayout()
        self._current_time = QLabel("00:00")
        self._current_time.setObjectName("current_time")
        bottom_layout.addWidget(self._current_time)

        self._total_time = QLabel("00:00")
        self._total_time.setObjectName("total_time")
        bottom_layout.addWidget(self._total_time)

        self._trim_status = QLabel("No trim")
        self._trim_status.setObjectName("trim_status")
        bottom_layout.addWidget(self._trim_status)

        self._set_in_btn = QPushButton("Set In")
        self._set_in_btn.setObjectName("set_in_btn")
        self._set_in_btn.clicked.connect(self.set_trim_in)
        bottom_layout.addWidget(self._set_in_btn)

        self._set_out_btn = QPushButton("Set Out")
        self._set_out_btn.setObjectName("set_out_btn")
        self._set_out_btn.clicked.connect(self.set_trim_out)
        bottom_layout.addWidget(self._set_out_btn)

        self._clear_trim_btn = QPushButton("Clear Trim")
        self._clear_trim_btn.setObjectName("clear_trim_btn")
        self._clear_trim_btn.setToolTip("Clear the Set In/Set Out export range")
        self._clear_trim_btn.setEnabled(False)
        self._clear_trim_btn.clicked.connect(self.clear_trim)
        bottom_layout.addWidget(self._clear_trim_btn)

        main_layout.addLayout(bottom_layout)

    # ------------------------------------------------------------------
    # Player setup
    # ------------------------------------------------------------------

    def _setup_player(self) -> None:
        """Initialize QMediaPlayer and QAudioOutput."""
        self._media_player = QMediaPlayer()
        self._audio_output = QAudioOutput()
        self._media_player.setAudioOutput(self._audio_output)
        self._media_player.setVideoOutput(self._video_widget)

    # ------------------------------------------------------------------
    # Signal wiring
    # ------------------------------------------------------------------

    def _setup_signals(self) -> None:
        """Connect media player signals to UI."""
        self._media_player.positionChanged.connect(self._update_time_labels)
        self._media_player.durationChanged.connect(self._update_slider_range)
        if hasattr(self._media_player, "playbackStateChanged"):
            self._media_player.playbackStateChanged.connect(self._handle_state_changed)
        elif hasattr(self._media_player, "stateChanged"):
            self._media_player.stateChanged.connect(self._handle_state_changed)
        self._timeline_slider.valueChanged.connect(self._seek)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_preview_engine(self, engine) -> None:
        """Attach the timeline preview engine owned by the main window."""
        self._preview_engine = engine
        if engine is not None:
            self._preview_fps = float(getattr(engine, "fps", 30.0) or 30.0)
            engine.position_changed.connect(self._on_preview_position)

    def set_preview_active(self, active: bool) -> None:
        """Switch the video surface between timeline preview and source media."""
        self._preview_active = bool(active)
        if self._preview_active and self._media_player is not None:
            self._media_player.pause()
        self._video_widget.setVisible(not self._preview_active)
        self._preview_widget.setVisible(self._preview_active)

    def show_preview_frame(self, image) -> None:
        """Display a decoded timeline frame in the Program Monitor."""
        self.set_preview_active(True)
        self._preview_widget.set_frame(image)

    def clear_preview(self) -> None:
        """Return the Program Monitor to source-media playback."""
        self.set_preview_active(False)
        self._preview_widget.clear()

    def is_preview_active(self) -> bool:
        """Return whether the timeline preview engine owns the video surface."""
        return bool(self._preview_active)

    def toggle_play(self) -> None:
        """Toggle playback on the active surface (preview engine or media player).

        This is the exact handler behind the Play button; keyboard
        shortcuts route here so Space and the button share one clock.
        """
        self._toggle_play()

    # ------------------------------------------------------------------
    # Shuttle (J/K/L) and go-to start/end
    # ------------------------------------------------------------------

    def goto_start(self) -> None:
        """Seek to position zero on the active surface."""
        self._reset_shuttle()
        self.seek_to(0)

    def goto_end(self) -> None:
        """Seek to the end of the active surface."""
        self._reset_shuttle()
        if self._preview_engine is not None and self._preview_active:
            target = self._timeline_slider.maximum()
            if target <= 0:
                target = self._media_player.duration()
        else:
            target = self._media_player.duration()
        self.seek_to(max(0, int(target or 0)))

    def set_shuttle_rate(self, rate: float) -> float:
        """Apply an explicit shuttle rate; returns the applied rate."""
        try:
            rate = float(rate)
        except (TypeError, ValueError):
            rate = 0.0
        self._shuttle_rate = rate
        if self._preview_engine is not None and self._preview_active:
            return float(self._preview_engine.set_shuttle_rate(rate))
        if rate == 0.0:
            self._shuttle_timer.stop()
            self._media_player.setPlaybackRate(1.0)
            self._media_player.pause()
        elif rate > 0:
            self._shuttle_timer.stop()
            self._media_player.setPlaybackRate(rate)
            self._media_player.play()
        else:
            # No reliable native reverse on this backend: pause and
            # step backwards frame-by-frame on a timer (audio off).
            self._media_player.setPlaybackRate(1.0)
            self._media_player.pause()
            fps = self._preview_fps if self._preview_fps > 0 else 30.0
            self._shuttle_timer.setInterval(max(1, int(round(1000.0 / fps))))
            self._shuttle_timer.start()
        return rate

    def get_shuttle_rate(self) -> float:
        return self._shuttle_rate

    def shuttle_step(self, direction: int) -> float:
        """Advance the J/L shuttle one step; returns the applied rate."""
        rate = shuttle_rate_after(self._shuttle_rate, direction)
        return self.set_shuttle_rate(rate)

    def shuttle_pause(self) -> float:
        """Stop the shuttle (K); returns 0.0."""
        return self.set_shuttle_rate(0.0)

    def _shuttle_tick(self) -> None:
        if self._preview_engine is not None and self._preview_active:
            return  # engine owns its own stepping timer
        if self._shuttle_rate >= 0:
            self._shuttle_timer.stop()
            return
        fps = self._preview_fps if self._preview_fps > 0 else 30.0
        step_ms = int(round(abs(self._shuttle_rate) * 1000.0 / fps))
        position = self._media_player.position()
        if position <= 0 or step_ms <= 0:
            self.set_shuttle_rate(0.0)
            return
        self._media_player.setPosition(max(0, position - step_ms))

    def _reset_shuttle(self) -> None:
        """Cancel shuttle mode without touching normal play state."""
        self._shuttle_timer.stop()
        self._shuttle_rate = 0.0
        engine = self._preview_engine
        if engine is not None and hasattr(engine, "set_shuttle_rate"):
            # Only stop the engine when a shuttle is actually running;
            # an unconditional set_shuttle_rate(0) would pause normal
            # playback paths (toggle-play) that never shuttle.
            getter = getattr(engine, "get_shuttle_rate", None)
            try:
                rate = (
                    float(getter())
                    if callable(getter)
                    else float(getattr(engine, "_shuttle_rate", 0.0) or 0.0)
                )
            except (TypeError, ValueError):
                rate = 0.0
            if rate:
                engine.set_shuttle_rate(0.0)
        if self._media_player is not None:
            try:
                self._media_player.setPlaybackRate(1.0)
            except Exception:
                pass

    def showEvent(self, event) -> None:  # noqa: N802 (Qt override name)
        super().showEvent(event)
        self._fit_timecode_entry()

    def _fit_timecode_entry(self) -> None:
        """Size the editable timecode to its text at the current font/DPI."""
        entry = getattr(self, "_timecode_entry", None)
        if entry is None:
            return
        needed = entry.fontMetrics().horizontalAdvance("00:00:00:00") + 22
        if entry.minimumWidth() != needed:
            entry.setFixedWidth(needed)

    def _on_timecode_entry(self) -> None:
        """Seek from the typed timecode; invalid input flashes + restores."""
        text = self._timecode_entry.text()
        position = parse_timecode(text, self._preview_fps)
        if position is None:
            self._timecode_entry.setProperty("timecodeInvalid", True)
            self._timecode_entry.style().unpolish(self._timecode_entry)
            self._timecode_entry.style().polish(self._timecode_entry)
            self._timecode_entry.setText(self.monitor_timecode.text())
            QTimer.singleShot(900, self._clear_entry_invalid)
            self.message_requested.emit(f"Invalid timecode: {text.strip()!r}")
            return
        self.seek_to(position)
        self._timecode_entry.setText(format_timecode(position, self._preview_fps))

    def _clear_entry_invalid(self) -> None:
        self._timecode_entry.setProperty("timecodeInvalid", False)
        self._timecode_entry.style().unpolish(self._timecode_entry)
        self._timecode_entry.style().polish(self._timecode_entry)

    def seek_to(self, position_ms: int) -> None:
        """Seek the program monitor without echoing back to the timeline."""
        position = max(0, int(position_ms))
        if self._preview_engine is not None and self._preview_active:
            self._preview_position_ms = position
            self._preview_engine.seek(
                frame_from_ms(position, self._preview_engine.fps)
            )
            self._timeline_slider.blockSignals(True)
            self._timeline_slider.setValue(position)
            self._timeline_slider.blockSignals(False)
            return
        self._media_player.setPosition(position)
        self._timeline_slider.blockSignals(True)
        self._timeline_slider.setValue(min(position, self._timeline_slider.maximum()))
        self._timeline_slider.blockSignals(False)
        self._update_time_labels()

    def load_media(self, path: Path, preview_path=None) -> None:
        """Load media file into the player.

        Parameters
        ----------
        path: Path
            Original media file (kept in ``_media_path`` for export).
        preview_path: optional
            H.264 proxy to actually feed QMediaPlayer when the original
            codec/resolution would black-screen; defaults to *path*.
        """
        self._media_path = Path(path)
        self._preview_path = Path(preview_path) if preview_path else self._media_path
        self._reset_shuttle()
        self.set_preview_active(False)
        self._media_player.setSource(QUrl.fromLocalFile(str(self._preview_path)))
        self._media_player.play()
        self._is_playing = True
        self._update_time_labels()

    def _current_position(self) -> int:
        """Timeline position in preview, else the media player's position.

        Set In/Set Out define the *export range* on the timeline, so
        while the preview surface is active the trim points must come
        from the preview clock, not the source media player (whose
        position is unrelated to the timeline).
        """
        if getattr(self, "_preview_active", False):
            return int(getattr(self, "_preview_position_ms", 0) or 0)
        return int(self._media_player.position())

    def set_trim_in(self, position: Optional[int] = None) -> None:
        """Set the trim in position.

        Parameters
        ----------
        position: int | None, optional
            Position in milliseconds. If None or boolean from signal, uses current player position.
        """
        if position is None or isinstance(position, bool):
            position = self._current_position()
        self._trim_in = position
        self._update_trim_status()
        self.trim_changed.emit(int(self._trim_in), int(self._trim_out))

    def set_trim_out(self, position: Optional[int] = None) -> None:
        """Set the trim out position.

        Parameters
        ----------
        position: int | None, optional
            Position in milliseconds. If None or boolean from signal, uses current player position.
        """
        if position is None or isinstance(position, bool):
            position = self._current_position()
        self._trim_out = position
        self._update_trim_status()
        self.trim_changed.emit(int(self._trim_in), int(self._trim_out))

    def clear_trim(self) -> None:
        """Clear the Set In/Set Out export range back to the full timeline."""
        self._trim_in = 0
        self._trim_out = 0
        self._update_trim_status()
        self.trim_changed.emit(0, 0)

    def get_trim_range(self) -> Tuple[int, int]:
        """Get the current trim range.

        Returns
        -------
        tuple[int, int]
            (trim_in, trim_out) in milliseconds.
        """
        return self._trim_in, self._trim_out

    def set_trim_range(self, trim_in: int, trim_out: int) -> None:
        """Restore saved trim points directly (project load).

        Unlike :meth:`set_trim_in`/:meth:`set_trim_out` this takes both
        points explicitly and never reads the player position, so it is
        safe to call before any media is loaded.
        """
        self._trim_in = int(trim_in)
        self._trim_out = int(trim_out)
        self._update_trim_status()

    # ------------------------------------------------------------------
    # Playback control helpers
    # ------------------------------------------------------------------

    def _step_frame(self, delta: int) -> None:
        """Step one frame in the active monitor."""
        self._reset_shuttle()
        if self._preview_engine is not None and self._preview_active:
            frame = frame_from_ms(self._preview_position_ms, self._preview_fps)
            self._preview_engine.seek(max(0, frame + delta))
            return
        frame = frame_from_ms(self._media_player.position(), self._preview_fps)
        self._media_player.setPosition(ms_from_frame(frame + delta, self._preview_fps))

    def _toggle_fullscreen(self, enabled: bool) -> None:
        target = (
            self._preview_widget
            if self._preview_active
            else self._video_widget
        )
        if target is None:
            return
        # QWidget.setFullScreen is a protected slot; use the public show* API.
        if enabled:
            target.showFullScreen()
        else:
            target.showNormal()

    def _on_preview_position(self, position_ms: int) -> None:
        """Keep the monitor timecode aligned with the preview engine."""
        if self._preview_engine is not None:
            self._preview_fps = float(
                getattr(self._preview_engine, "fps", self._preview_fps)
            )
        self._preview_position_ms = int(position_ms)
        self._update_time_labels()

    def _toggle_play(self) -> None:
        """Toggle playback."""
        self._reset_shuttle()
        if self._preview_engine is not None and self._preview_active:
            if self._preview_engine.is_playing:
                self._preview_engine.pause()
            else:
                self._preview_engine.play()
            return
        current_state = (
            self._media_player.playbackState()
            if hasattr(self._media_player, "playbackState")
            else self._media_player.state()
        )
        if current_state == QMediaPlayer.PlayingState:
            self._media_player.pause()
        else:
            self._media_player.play()

    def _toggle_pause(self) -> None:
        """Pause playback."""
        self._reset_shuttle()
        if self._preview_engine is not None and self._preview_active:
            self._preview_engine.pause()
            return
        self._media_player.pause()

    def _stop(self) -> None:
        """Stop playback and reset player."""
        self._reset_shuttle()
        if self._preview_engine is not None and self._preview_active:
            self._preview_engine.stop()
            return
        self._media_player.stop()
        self._is_playing = False
        self._update_time_labels()

    def _seek(self, position: int) -> None:
        """Seek to a position.

        Parameters
        ----------
        position: int
            Position in milliseconds.
        """
        self._media_player.setPosition(position)

    # ------------------------------------------------------------------
    # Time label updates
    # ------------------------------------------------------------------

    def _update_time_labels(self) -> None:
        """Update current/total time labels."""
        if self._preview_engine is not None and self._preview_active:
            position = self._preview_position_ms
        else:
            position = self._media_player.position()
        duration = self._media_player.duration()

        current_time = QTime(0, 0).addMSecs(position)
        total_time = QTime(0, 0).addMSecs(duration)

        self._current_time.setText(current_time.toString("mm:ss"))
        self._total_time.setText(total_time.toString("mm:ss"))
        self.monitor_timecode.setText(format_timecode(position, self._preview_fps))
        entry = getattr(self, "_timecode_entry", None)
        if entry is not None and not entry.hasFocus():
            entry.setText(self.monitor_timecode.text())
            # setText parks the cursor at the end, which makes a narrow
            # entry scroll and clip its LEFT edge; show the start instead.
            entry.setCursorPosition(0)

    def _update_slider_range(self, duration: int) -> None:
        """Update the timeline slider range."""
        self._timeline_slider.setRange(0, duration)

    # ------------------------------------------------------------------
    # Trim status updates
    # ------------------------------------------------------------------

    def _update_trim_status(self) -> None:
        """Update the trim status label and the Clear Trim button state."""
        if self._trim_in == 0 and self._trim_out == 0:
            self._trim_status.setText("No trim")
        else:
            self._trim_status.setText(f"Trim: {self._trim_in}ms–{self._trim_out}ms")
        clear_btn = getattr(self, "_clear_trim_btn", None)
        if clear_btn is not None:
            clear_btn.setEnabled(
                not (self._trim_in == 0 and self._trim_out == 0)
            )

    # ------------------------------------------------------------------
    # State handling
    # ------------------------------------------------------------------

    def _handle_state_changed(self, state: int) -> None:
        """Handle media player state changes.

        Parameters
        ----------
        state: int
            QMediaPlayer state.
        """
        if state == QMediaPlayer.PlayingState:
            self.play_btn.setText("Pause")
            set_theme_icon(self.play_btn, "pause")
            self.pause_btn.setText("Play")
            set_theme_icon(self.pause_btn, "play")
            self._is_playing = True
        elif state == QMediaPlayer.PausedState:
            self.play_btn.setText("Play")
            set_theme_icon(self.play_btn, "play")
            self.pause_btn.setText("Pause")
            set_theme_icon(self.pause_btn, "pause")
            self._is_playing = False
        elif state == QMediaPlayer.StoppedState:
            self.play_btn.setText("Play")
            set_theme_icon(self.play_btn, "play")
            self.pause_btn.setText("Pause")
            set_theme_icon(self.pause_btn, "pause")
            self._is_playing = False
            self._update_time_labels()