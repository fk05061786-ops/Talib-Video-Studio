"""Monitor panel for Talib Video Studio.

Provides Source and Program monitor switching, playback, frame-accurate
stepping, scrubbing, and timecode/In-Out overlays using a Premiere
Pro-inspired dark theme.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal, QTimer, QUrl
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QLineEdit,
    QSlider,
    QFrame,
)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtMultimediaWidgets import QVideoWidget

from src.ui.icons import set_theme_icon
from src.ui.panels.base_panel import BasePanel
from src.ui.preview_engine import FrameDisplayWidget, PreviewEngine
from src.core.media import get_media_info
from src.core.timeline_ops import frame_from_ms
from src.core.timecode import (
    format_timecode,
    parse_timecode,
    shuttle_rate_after,
    step_position,
)

NO_TIMECODE = "--:--:--:--"


class _FFmpegSourcePlayer:
    """QMediaPlayer-shaped adapter backed by the FFmpeg preview engine.

    Windows Media Foundation backends repeatedly failed to load/decode
    files in the frozen EXE (black Source Monitor, position stuck at 0),
    so the Source Monitor decodes through the same FFmpeg preview engine
    as the Program Monitor, fed a one-clip timeline state for the loaded
    file. Forward shuttle rates step frames through the engine; reverse
    shuttle is handled by ``MonitorPanel``'s timer stepping via
    ``setPosition`` (genuine stepping, audio off).
    """

    def __init__(self, panel: "MonitorPanel") -> None:
        self._panel = panel
        self._path = ""
        self._duration_ms = 0
        self._position_ms = 0
        self._rate = 1.0
        self.engine = PreviewEngine(
            cache_bytes=64 * 1024 * 1024, parent=panel
        )
        self.engine.set_state_provider(panel._source_preview_state)
        self.engine.frame_ready.connect(panel._source_video.set_frame)
        self.engine.position_changed.connect(self._on_engine_position)
        self.engine.playing_changed.connect(self._on_engine_playing)

    def _on_engine_position(self, position_ms: int) -> None:
        self._position_ms = int(position_ms)
        self._panel._on_player_position(self, self._position_ms)

    def _on_engine_playing(self, playing: bool) -> None:
        self._panel._on_player_state(
            self,
            QMediaPlayer.PlayingState if playing else QMediaPlayer.PausedState,
        )

    def setSource(self, source, info=None) -> None:  # noqa: N802 - QMediaPlayer-shaped API
        path = source.toLocalFile() if hasattr(source, "toLocalFile") else str(source or "")
        self._path = str(path or "")
        if info is None:
            info = get_media_info(self._path) if self._path else {}
        try:
            seconds = float(info.get("duration", 0) or 0)
        except (TypeError, ValueError):
            seconds = 0.0
        self._duration_ms = int(seconds * 1000) if seconds > 0 else 0
        self._position_ms = 0
        self._rate = 1.0
        # Keep the engine in the media's fps/resolution so emitted
        # positions convert back to the same milliseconds the panel uses.
        try:
            rate = float(info.get("fps", 30.0) or 30.0)
        except (TypeError, ValueError):
            rate = 30.0
        self.engine.set_project(rate, str(info.get("resolution") or "1920x1080"))
        self.engine.seek(0)

    def position(self) -> int:
        return int(self._position_ms)

    def duration(self) -> int:
        return int(self._duration_ms)

    def setPosition(self, position_ms: int) -> None:  # noqa: N802
        try:
            position = int(position_ms)
        except (TypeError, ValueError):
            return
        position = max(0, position)
        if self._duration_ms > 0:
            position = min(position, self._duration_ms)
        self._position_ms = position
        fps = float(getattr(self._panel, "_fps", 30.0) or 30.0)
        self.engine.seek(frame_from_ms(position, fps))

    def play(self) -> None:
        if self._rate > 1.0:
            self.engine.set_shuttle_rate(float(self._rate))
        else:
            self.engine.play()

    def pause(self) -> None:
        self.engine.pause()

    def stop(self) -> None:
        self._rate = 1.0
        self._position_ms = 0
        self.engine.stop()

    def setPlaybackRate(self, rate: float) -> None:  # noqa: N802
        try:
            value = float(rate)
        except (TypeError, ValueError):
            value = 1.0
        self._rate = value
        if value > 1.0:
            self.engine.set_shuttle_rate(value)
        elif self.engine.get_shuttle_rate() > 1.0:
            self.engine.set_shuttle_rate(0.0)

    def playbackState(self):
        return (
            QMediaPlayer.PlayingState
            if self.engine.is_playing
            else QMediaPlayer.PausedState
        )

    def shutdown(self) -> None:
        self.engine.shutdown()


class MonitorPanel(BasePanel):
    """Monitor panel with source/program views and playback controls.

    Emits ``in_point_set`` when In point is set, ``out_point_set`` when
    Out point is set, ``playhead_position`` when the viewed position changes,
    and ``monitor_switched`` when Source/Program is switched.
    """

    append_to_timeline_requested = Signal(str)
    insert_at_playhead_requested = Signal(str)
    in_point_set = Signal(int)
    out_point_set = Signal(int)
    playhead_position = Signal(int)
    monitor_switched = Signal(str)
    message_requested = Signal(str)

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        mode: Optional[str] = None,
    ):
        self._locked_mode = mode if mode in ("source", "program") else None
        self._source_player: Optional[object] = None
        self._program_player: Optional[QMediaPlayer] = None
        self._video_widget: Optional[QVideoWidget] = None
        self._is_scrubbing = False
        self._in_point: Optional[int] = None
        self._out_point: Optional[int] = None
        self._last_position = 0
        self._active_monitor = "source"
        self._fps = 30.0
        self._source_path: Optional[str] = None
        self._program_path: Optional[str] = None
        self._shuttle_rate = 0.0
        super().__init__(parent)
        self._shuttle_timer = QTimer(self)
        self._shuttle_timer.setInterval(33)
        self._shuttle_timer.timeout.connect(self._shuttle_tick)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def setup_ui(self) -> None:
        """Build the monitor panel UI with Premiere Pro-inspired dark theme."""
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(4)

        # Header + Source/Program switch
        header_layout = QHBoxLayout()
        header = QLabel("Monitor")
        header.setObjectName("panel-title")
        header_layout.addWidget(header)
        header_layout.addStretch(1)

        self._source_tab_btn = QPushButton("Source")
        self._source_tab_btn.setObjectName("primary-action")
        self._source_tab_btn.setCheckable(True)
        self._source_tab_btn.setChecked(True)
        self._source_tab_btn.clicked.connect(
            lambda _checked: self.set_active_monitor("source")
        )
        self._program_tab_btn = QPushButton("Program")
        self._program_tab_btn.setObjectName("primary-action")
        self._program_tab_btn.setCheckable(True)
        self._program_tab_btn.clicked.connect(
            lambda _checked: self.set_active_monitor("program")
        )
        header_layout.addWidget(self._source_tab_btn)
        header_layout.addWidget(self._program_tab_btn)
        main_layout.addLayout(header_layout)

        # Split view container
        split_container = QWidget()
        split_container.setObjectName("panel-container")
        split_layout = QHBoxLayout(split_container)
        split_layout.setContentsMargins(0, 0, 0, 0)

        # Source monitor
        self._source_frame = QFrame()
        self._source_frame.setObjectName("monitor-display-frame")
        self._source_frame.setProperty("monitorActive", True)
        source_layout = QVBoxLayout(self._source_frame)
        source_layout.setContentsMargins(4, 4, 4, 4)
        self._source_label = QLabel("Source Monitor")
        self._source_label.setAlignment(Qt.AlignCenter)
        self._source_label.setObjectName("monitor-label")
        # Compact Premiere-style monitor: the dock tab already titles
        # this panel "Source Monitor", so the inner label is redundant
        # chrome over the video. Hidden (kept for existing references).
        self._source_label.setVisible(False)
        source_layout.addWidget(self._source_label)
        self._source_video = FrameDisplayWidget()
        self._source_video.setMinimumHeight(110)
        source_layout.addWidget(self._source_video, 1)
        self._source_overlay = self._make_overlay(self._source_video, "SOURCE")
        split_layout.addWidget(self._source_frame, 1)

        # Program monitor
        self._program_frame = QFrame()
        self._program_frame.setObjectName("monitor-display-frame")
        self._program_frame.setProperty("monitorActive", False)
        program_layout = QVBoxLayout(self._program_frame)
        program_layout.setContentsMargins(4, 4, 4, 4)
        self._program_label = QLabel("Program Monitor")
        self._program_label.setAlignment(Qt.AlignCenter)
        self._program_label.setObjectName("monitor-label")
        self._program_label.setVisible(False)
        program_layout.addWidget(self._program_label)
        self._program_video = QVideoWidget()
        self._program_video.setMinimumHeight(110)
        program_layout.addWidget(self._program_video, 1)
        self._program_overlay = self._make_overlay(self._program_video, "PROGRAM")
        split_layout.addWidget(self._program_frame, 1)

        main_layout.addWidget(split_container, 2)
        if self._locked_mode == "source":
            self._source_tab_btn.setVisible(False)
            self._program_tab_btn.setVisible(False)
            self._program_frame.setVisible(False)
        elif self._locked_mode == "program":
            self._source_tab_btn.setVisible(False)
            self._program_tab_btn.setVisible(False)
            self._source_frame.setVisible(False)

        # Controls area
        controls_frame = QFrame()
        controls_frame.setObjectName("panel-container")
        # Premium Phase 3: mark as the unified monitor transport bar
        # (additive property; existing panel-container styling kept).
        controls_frame.setProperty("transportBar", True)
        controls_layout = QVBoxLayout(controls_frame)
        controls_layout.setContentsMargins(8, 8, 8, 8)
        controls_layout.setSpacing(2)

        # Timecode + In/Out readout
        time_layout = QHBoxLayout()
        self._timecode_label = QLabel("00:00:00:00")
        self._timecode_label.setObjectName("timecode-display")
        time_layout.addWidget(self._timecode_label)
        self._timecode_entry = QLineEdit()
        self._timecode_entry.setObjectName("timecode-entry")
        self._timecode_entry.setFixedWidth(84)
        self._timecode_entry.setText("00:00:00:00")
        self._timecode_entry.setToolTip(
            "Go to timecode (HH:MM:SS:FF or seconds) — Enter to seek"
        )
        self._timecode_entry.editingFinished.connect(self._on_timecode_entry)
        time_layout.addWidget(self._timecode_entry)
        time_layout.addStretch(1)
        controls_layout.addLayout(time_layout)

        # In/Out readout on its own row: full-width text stays readable
        # while the timecode row above can shrink with the dock.
        self._in_out_label = QLabel(f"In: {NO_TIMECODE}   Out: {NO_TIMECODE}")
        self._in_out_label.setObjectName("in-out-display")
        inout_layout = QHBoxLayout()
        inout_layout.addWidget(self._in_out_label)
        inout_layout.addStretch(1)
        controls_layout.addLayout(inout_layout)

        # Scrubber
        self._scrubber = QSlider(Qt.Horizontal)
        self._scrubber.setRange(0, 10000)
        self._scrubber.setTickPosition(QSlider.TicksBelow)
        self._scrubber.setTickInterval(1000)
        self._scrubber.valueChanged.connect(self._on_scrub)
        self._scrubber.setObjectName("monitor-scrubber")
        controls_layout.addWidget(self._scrubber)

        # Trim controls — compact Premiere-style mark buttons instead
        # of the oversized primary-action "Set In/Set Out" bar.
        trim_layout = QHBoxLayout()
        self._set_in_btn = QPushButton("{")
        self._set_in_btn.setObjectName("monitor-mark-in")
        self._set_in_btn.setToolTip("Mark In (I)")
        self._set_in_btn.setFixedSize(36, 24)
        self._set_in_btn.clicked.connect(self._set_in_point)
        self._set_out_btn = QPushButton("}")
        self._set_out_btn.setObjectName("monitor-mark-out")
        self._set_out_btn.setToolTip("Mark Out (O)")
        self._set_out_btn.setFixedSize(36, 24)
        self._set_out_btn.clicked.connect(self._set_out_point)
        self._clear_trim_btn = QPushButton("×")
        self._clear_trim_btn.setObjectName("monitor-clear-trim")
        self._clear_trim_btn.setToolTip("Clear In/Out")
        self._clear_trim_btn.setFixedSize(36, 24)
        self._clear_trim_btn.clicked.connect(self._clear_trim)
        trim_layout.addWidget(self._set_in_btn)
        trim_layout.addWidget(self._set_out_btn)
        trim_layout.addWidget(self._clear_trim_btn)
        controls_layout.addLayout(trim_layout)

        # Playback + frame stepping controls
        play_layout = QHBoxLayout()
        self._goto_start_btn = QPushButton("|◀")
        self._goto_start_btn.setObjectName("goto_start_btn")
        self._goto_start_btn.clicked.connect(self.goto_start)
        self._step_back_btn = QPushButton("< Frame")
        set_theme_icon(self._step_back_btn, "prev-frame")
        self._step_back_btn.clicked.connect(lambda: self.step_frame(-1))
        self._play_btn = QPushButton("Play")
        set_theme_icon(self._play_btn, "play")
        self._play_btn.clicked.connect(self._toggle_play)
        self._pause_btn = QPushButton("Pause")
        set_theme_icon(self._pause_btn, "pause")
        self._pause_btn.clicked.connect(self._toggle_pause)
        self._stop_btn = QPushButton("Stop")
        set_theme_icon(self._stop_btn, "stop")
        self._stop_btn.clicked.connect(self._stop)
        self._step_fwd_btn = QPushButton("Frame >")
        set_theme_icon(self._step_fwd_btn, "next-frame")
        self._step_fwd_btn.clicked.connect(lambda: self.step_frame(1))
        self._goto_end_btn = QPushButton("▶|")
        self._goto_end_btn.setObjectName("goto_end_btn")
        self._goto_end_btn.clicked.connect(self.goto_end)
        self._append_btn = QPushButton("Append")
        self._append_btn.setObjectName("monitor-append-btn")
        self._append_btn.clicked.connect(self._on_append_clicked)
        self._insert_btn = QPushButton("Insert")
        self._insert_btn.setObjectName("monitor-insert-btn")
        self._insert_btn.clicked.connect(self._on_insert_clicked)
        for button, tip in (
            (self._goto_start_btn, "Go to start (Home)"),
            (self._step_back_btn, "Step one frame backward"),
            (self._play_btn, "Play"),
            (self._pause_btn, "Pause"),
            (self._stop_btn, "Stop"),
            (self._step_fwd_btn, "Step one frame forward"),
            (self._goto_end_btn, "Go to end (End)"),
            (self._append_btn, "Append source clip to timeline targets"),
            (self._insert_btn, "Insert marked source range at Program playhead"),
        ):
            button.setToolTip(tip)
            button.setFixedHeight(24)
        # Two compact transport rows (instead of one 9-button row) so the
        # Source Monitor can sit in a narrow dock without clipping.
        play_layout.addWidget(self._goto_start_btn)
        play_layout.addWidget(self._step_back_btn)
        play_layout.addWidget(self._play_btn)
        play_layout.addWidget(self._pause_btn)
        play_layout.addStretch(1)
        controls_layout.addLayout(play_layout)

        transport_layout = QHBoxLayout()
        transport_layout.addWidget(self._stop_btn)
        transport_layout.addWidget(self._step_fwd_btn)
        transport_layout.addWidget(self._goto_end_btn)
        transport_layout.addStretch(1)
        controls_layout.addLayout(transport_layout)

        trim_layout.addWidget(self._append_btn)
        trim_layout.addWidget(self._insert_btn)
        trim_layout.addStretch(1)

        main_layout.addWidget(controls_frame)

    @staticmethod
    def _make_overlay(video_widget: QWidget, title: str) -> QLabel:
        """Create a timecode overlay as a child of a video widget."""
        overlay = QLabel(video_widget)
        overlay.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        overlay.setObjectName("monitor-overlay")
        overlay.setText(f"{title}\n{NO_TIMECODE}")
        overlay.setGeometry(4, 4, max(0, video_widget.width() - 8), 56)
        overlay.raise_()
        return overlay

    def resizeEvent(self, event) -> None:
        """Keep overlays sized to their video widgets."""
        super().resizeEvent(event)
        if not hasattr(self, "_source_overlay"):
            return
        for overlay, video in (
            (self._source_overlay, self._source_video),
            (self._program_overlay, self._program_video),
        ):
            overlay.setGeometry(4, 4, max(0, video.width() - 8), 56)

    # ------------------------------------------------------------------
    # Signal wiring
    # ------------------------------------------------------------------

    def connect_signals(self) -> None:
        """Create players and wire playback/scrub signals for both monitors.

        The Source Monitor is backed by the FFmpeg preview engine (see
        :class:`_FFmpegSourcePlayer`); the Program side of this panel
        keeps ``QMediaPlayer`` (the app's Program Monitor is
        ``VideoPlayerWidget`` with its own preview engine).
        """
        self._source_player = _FFmpegSourcePlayer(self)

        self._program_player = QMediaPlayer()
        self._program_audio = QAudioOutput()
        self._program_player.setAudioOutput(self._program_audio)
        self._program_player.setVideoOutput(self._program_video)

        player = self._program_player
        player.positionChanged.connect(
            lambda pos, p=player: self._on_player_position(p, pos)
        )
        player.durationChanged.connect(
            lambda dur, p=player: self._on_player_duration(p, dur)
        )
        if hasattr(player, "playbackStateChanged"):
            player.playbackStateChanged.connect(
                lambda state, p=player: self._on_player_state(p, state)
            )
        elif hasattr(player, "stateChanged"):
            player.stateChanged.connect(
                lambda state, p=player: self._on_player_state(p, state)
            )
        if self._locked_mode:
            self.set_active_monitor(self._locked_mode)

    def set_ffmpeg_bins(self, ffmpeg_bin: str, ffprobe_bin: str) -> None:
        """Point the Source Monitor's preview engine at the FFmpeg bins."""
        engine = getattr(self._source_player, "engine", None)
        if engine is not None:
            engine.set_bins(ffmpeg_bin, ffprobe_bin)

    def _source_preview_state(self):
        """One-clip timeline state for the loaded source file (or None)."""
        player = getattr(self, "_source_player", None)
        path = str(getattr(player, "_path", "") or "")
        duration_ms = int(getattr(player, "_duration_ms", 0) or 0)
        if not path or duration_ms <= 0:
            return None
        clip = {
            "id": "source",
            "name": path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1],
            "path": path,
            "start": 0,
            "duration": duration_ms,
            "track_index": 0,
            "in_point_ms": 0,
            "out_point_ms": duration_ms,
            "speed": 1.0,
        }
        return {
            "clips": [clip],
            "track_types": {0: "video"},
            "fps": self._fps,
            "resolution": "1920x1080",
            "defaults": {},
        }

    def closeEvent(self, event) -> None:
        shutdown = getattr(getattr(self, "_source_player", None), "shutdown", None)
        if callable(shutdown):
            try:
                shutdown()
            except Exception:
                pass
        super().closeEvent(event)

    # ------------------------------------------------------------------
    # Source / Program switching
    # ------------------------------------------------------------------

    def active_player(self) -> Optional[QMediaPlayer]:
        """Return the player for the currently active monitor."""
        return self._source_player if self._active_monitor == "source" else self._program_player

    def set_active_monitor(self, which: str) -> None:
        """Switch the active monitor between ``"source"`` and ``"program"``."""
        if which not in ("source", "program"):
            return
        if self._locked_mode and which != self._locked_mode:
            return
        self._active_monitor = which
        self._reset_shuttle()
        self._source_tab_btn.setChecked(which == "source")
        self._program_tab_btn.setChecked(which == "program")

        active = self.active_player()
        for player in (self._source_player, self._program_player):
            if player is not None and player is not active:
                player.pause()

        for frame, is_active in (
            (self._source_frame, which == "source"),
            (self._program_frame, which == "program"),
        ):
            frame.setProperty("monitorActive", is_active)
            style = frame.style()
            style.unpolish(frame)
            style.polish(frame)
            frame.update()

        if active is not None:
            self._set_scrubber(maximum=max(0, active.duration()), value=active.position())
            self._update_timecode(active.position())
        self.monitor_switched.emit(which)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_fps(self, fps: float) -> None:
        """Set the frame rate used for timecode and frame stepping."""
        try:
            value = float(fps)
        except (TypeError, ValueError):
            value = 30.0
        self._fps = value if value > 0 else 30.0
        self._update_timecode(self._last_position)

    def set_source_media(self, path: str, info=None, preview_path=None) -> None:
        """Load source media into the source monitor and select it.

        ``_source_path`` always stays the original file (append/insert
        matching); *preview_path* (an H.264 proxy) is what actually
        decodes when the original would black-screen.
        """
        self._source_path = str(path)
        preview = str(preview_path) if preview_path else self._source_path
        self._source_preview_path = preview
        if info is None:
            info = get_media_info(self._source_path)
        if isinstance(self._source_player, _FFmpegSourcePlayer):
            self._source_player.setSource(
                QUrl.fromLocalFile(preview), info=info
            )
        else:
            self._source_player.setSource(QUrl.fromLocalFile(preview))
        self.set_fps(info.get("fps", 30.0))
        duration = info.get("duration", 0.0)
        if duration:
            self._set_scrubber(maximum=int(duration * 1000), value=0)
        self._in_point = None
        self._out_point = None
        self.set_active_monitor("source")
        self._update_timecode(0)

    def set_program_media(self, path: str, info=None, preview_path=None) -> None:
        """Load program media into the program monitor and select it."""
        self._program_path = str(path)
        preview = str(preview_path) if preview_path else self._program_path
        self._program_preview_path = preview
        if info is None:
            info = get_media_info(self._program_path)
        if isinstance(self._program_player, _FFmpegSourcePlayer):
            self._program_player.setSource(
                QUrl.fromLocalFile(preview), info=info
            )
        else:
            self._program_player.setSource(QUrl.fromLocalFile(preview))
        self.set_fps(info.get("fps", 30.0))
        duration = info.get("duration", 0.0)
        if duration:
            self._set_scrubber(maximum=int(duration * 1000), value=0)
        self.set_active_monitor("program")
        self._update_timecode(0)

    def step_frame(self, delta_frames: int) -> None:
        """Move one or more frames forward/backward on the active monitor."""
        player = self.active_player()
        if player is None:
            return
        self._reset_shuttle()
        target = step_position(
            player.position(), delta_frames, self._fps, player.duration()
        )
        player.pause()
        player.setPosition(target)
        self._set_scrubber(value=target)
        self._update_timecode(target)
        self.playhead_position.emit(target)

    def set_position(self, position_ms: int) -> None:
        """Seek the active monitor from an external playhead (no echo emit)."""
        try:
            position = int(position_ms)
        except (TypeError, ValueError):
            return
        if position < 0:
            return
        player = self.active_player()
        duration = player.duration() if player is not None else 0
        if duration > 0:
            position = min(position, duration)
        self._last_position = position
        self._set_scrubber(value=position)
        self._update_timecode(position)
        if player is not None and player.position() != position:
            player.setPosition(position)

    def stop_all(self) -> None:
        """Stop both players (used during shutdown)."""
        self._reset_shuttle()
        for player in (self._source_player, self._program_player):
            if player is not None:
                player.stop()

    def play_pause(self) -> None:
        """Public toggle used by keyboard shortcuts."""
        self._toggle_play()

    def is_playing(self) -> bool:
        """Return whether the active monitor's media player is playing."""
        player = self.active_player()
        if player is None:
            return False
        state = (
            player.playbackState()
            if hasattr(player, "playbackState")
            else player.state()
        )
        return state == QMediaPlayer.PlayingState

    def pause_all(self) -> None:
        """Pause both monitors (used when another clock takes over playback)."""
        self._reset_shuttle()
        for player in (self._source_player, self._program_player):
            if player is not None:
                player.pause()

    def previous_frame(self) -> None:
        """Step one frame backward."""
        self.step_frame(-1)

    def next_frame(self) -> None:
        """Step one frame forward."""
        self.step_frame(1)

    def set_in(self) -> None:
        """Public In-point action used by keyboard shortcuts."""
        self._set_in_point()

    def set_out(self) -> None:
        """Public Out-point action used by keyboard shortcuts."""
        self._set_out_point()

    def clear_trim(self) -> None:
        """Public clear-trim action used by keyboard shortcuts."""
        self._clear_trim()

    def in_out_range(self):
        """Return the current (in_ms, out_ms) trim range; either may be None."""
        return (self._in_point, self._out_point)

    # ------------------------------------------------------------------
    # Go-to-start/end, J/K/L shuttle and timecode entry (Phase 3)
    # ------------------------------------------------------------------

    def goto_start(self) -> None:
        """Seek the active monitor to position 0."""
        self._reset_shuttle()
        player = self.active_player()
        if player is None:
            return
        player.pause()
        player.setPosition(0)
        self._last_position = 0
        self._set_scrubber(value=0)
        self._update_timecode(0)
        self.playhead_position.emit(0)

    def goto_end(self) -> None:
        """Seek the active monitor to its end."""
        self._reset_shuttle()
        player = self.active_player()
        if player is None:
            return
        duration = max(0, player.duration())
        player.pause()
        player.setPosition(duration)
        self._last_position = duration
        self._set_scrubber(value=duration)
        self._update_timecode(duration)
        self.playhead_position.emit(duration)

    def get_shuttle_rate(self) -> float:
        """Return the current shuttle rate (0 when stopped)."""
        return float(getattr(self, "_shuttle_rate", 0.0) or 0.0)

    def set_shuttle_rate(self, rate: float) -> float:
        """Apply an explicit shuttle rate to the active monitor.

        Forward rates use the media player's playback rate. Negative
        playback rates are unreliable on Windows Media Foundation, so
        reverse shuttle steps backwards on a timer instead (audio off).
        """
        try:
            value = float(rate)
        except (TypeError, ValueError):
            value = 0.0
        value = max(-4.0, min(4.0, value))
        player = self.active_player()
        if player is None:
            self._shuttle_rate = 0.0
            return 0.0
        timer = getattr(self, "_shuttle_timer", None)
        if value == 0.0:
            if timer is not None:
                timer.stop()
            self._shuttle_rate = 0.0
            try:
                player.setPlaybackRate(1.0)
            except Exception:
                pass
            player.pause()
            return 0.0
        if value > 0:
            if timer is not None:
                timer.stop()
            self._shuttle_rate = value
            try:
                player.setPlaybackRate(value)
            except Exception:
                pass
            player.play()
            return value
        # Reverse: genuine backward stepping (no native negative rate).
        try:
            player.setPlaybackRate(1.0)
        except Exception:
            pass
        player.pause()
        self._shuttle_rate = value
        if timer is not None:
            timer.setInterval(max(1, int(1000.0 / max(1.0, self._fps))))
            timer.start()
        return value

    def shuttle_step(self, direction: int) -> float:
        """Accelerate shuttle one step (J=-1, L=+1) and return the rate."""
        direction = 1 if direction > 0 else -1 if direction < 0 else 0
        if direction == 0:
            return self.shuttle_pause()
        return self.set_shuttle_rate(
            shuttle_rate_after(self.get_shuttle_rate(), direction)
        )

    def shuttle_pause(self) -> float:
        """Stop shuttle and pause (K key)."""
        return self.set_shuttle_rate(0.0)

    def _shuttle_tick(self) -> None:
        """Step backwards one shuttle increment per timer tick."""
        if self.get_shuttle_rate() >= 0:
            timer = getattr(self, "_shuttle_timer", None)
            if timer is not None:
                timer.stop()
            return
        player = self.active_player()
        if player is None:
            self._reset_shuttle()
            return
        pos = player.position()
        steps = abs(int(self._shuttle_rate)) or 1
        target = step_position(pos, -steps, self._fps, player.duration())
        if pos <= 0 or target == pos:
            self._reset_shuttle()
            player.pause()
            return
        player.setPosition(target)
        self._last_position = target
        self._set_scrubber(value=target)
        self._update_timecode(target)
        self.playhead_position.emit(target)
        if target <= 0:
            self._reset_shuttle()
            player.pause()

    def _reset_shuttle(self) -> None:
        timer = getattr(self, "_shuttle_timer", None)
        if timer is not None:
            timer.stop()
        self._shuttle_rate = 0.0
        player = self.active_player()
        if player is not None:
            try:
                player.setPlaybackRate(1.0)
            except Exception:
                pass

    def _on_timecode_entry(self) -> None:
        """Seek to the typed timecode, or flash+restore it when invalid."""
        entry = getattr(self, "_timecode_entry", None)
        if entry is None:
            return
        text = entry.text()
        ms = parse_timecode(text, self._fps)
        if ms is None:
            entry.setProperty("timecodeInvalid", True)
            style = entry.style()
            style.unpolish(entry)
            style.polish(entry)
            entry.update()
            entry.setText(self._timecode_label.text())
            QTimer.singleShot(900, self._clear_entry_invalid)
            self.message_requested.emit(
                f"Invalid timecode: {text!r} (use HH:MM:SS:FF or seconds)"
            )
            return
        self._clear_entry_invalid()
        self._reset_shuttle()
        self.set_position(ms)
        entry.setText(format_timecode(ms, self._fps))

    def _clear_entry_invalid(self) -> None:
        entry = getattr(self, "_timecode_entry", None)
        if entry is None:
            return
        if entry.property("timecodeInvalid"):
            entry.setProperty("timecodeInvalid", False)
            style = entry.style()
            style.unpolish(entry)
            style.polish(entry)
            entry.update()

    # ------------------------------------------------------------------
    # Player signal handlers
    # ------------------------------------------------------------------

    def _on_player_position(self, player: QMediaPlayer, position: int) -> None:
        """Reflect playback position and publish it to the timeline."""
        if player is not self.active_player() or self._is_scrubbing:
            return
        self._last_position = position
        self._set_scrubber(value=position)
        self._update_timecode(position)
        self.playhead_position.emit(position)

    def _on_player_duration(self, player: QMediaPlayer, duration: int) -> None:
        """Keep the scrubber range in sync with the active media."""
        if player is not self.active_player():
            return
        if duration > 0:
            self._set_scrubber(maximum=duration)
        self._update_timecode(player.position())

    def _on_player_state(self, player: QMediaPlayer, state: int) -> None:
        """Reflect playback state on the Play button."""
        if player is not self.active_player():
            return
        playing = state == QMediaPlayer.PlayingState
        self._play_btn.setText("Pause" if playing else "Play")
        set_theme_icon(self._play_btn, "pause" if playing else "play")

    # ------------------------------------------------------------------
    # Playback control helpers
    # ------------------------------------------------------------------

    def _toggle_play(self) -> None:
        """Play or pause the active monitor."""
        player = self.active_player()
        if player is None:
            return
        self._reset_shuttle()
        state = (
            player.playbackState()
            if hasattr(player, "playbackState")
            else player.state()
        )
        if state == QMediaPlayer.PlayingState:
            player.pause()
        else:
            player.play()

    def _toggle_pause(self) -> None:
        """Pause the active monitor."""
        self._reset_shuttle()
        player = self.active_player()
        if player is not None:
            player.pause()

    def _stop(self) -> None:
        """Stop the active monitor."""
        self._reset_shuttle()
        player = self.active_player()
        if player is not None:
            player.stop()

    # ------------------------------------------------------------------
    # Scrubbing
    # ------------------------------------------------------------------

    def _set_scrubber(
        self, value: Optional[int] = None, maximum: Optional[int] = None
    ) -> None:
        """Update the scrubber programmatically without retriggering scrub."""
        self._scrubber.blockSignals(True)
        if maximum is not None:
            self._scrubber.setRange(0, maximum)
        if value is not None:
            self._scrubber.setValue(value)
        self._scrubber.blockSignals(False)

    def _on_scrub(self, position: int) -> None:
        """Handle scrubber movement."""
        self._is_scrubbing = True
        self._last_position = position
        self._update_timecode(position)
        self.playhead_position.emit(position)
        QTimer.singleShot(100, self._update_scrub_position)

    def _update_scrub_position(self) -> None:
        """Seek the active player after a scrub gesture settles."""
        if not self._is_scrubbing:
            return
        self._is_scrubbing = False
        player = self.active_player()
        if player is not None:
            player.setPosition(self._last_position)

    # ------------------------------------------------------------------
    # Timecode / In-Out display
    # ------------------------------------------------------------------

    def _update_timecode(self, position: int) -> None:
        """Refresh timecode labels and both monitor overlays."""
        timecode = format_timecode(position, self._fps)
        in_tc = (
            format_timecode(self._in_point, self._fps)
            if self._in_point is not None
            else NO_TIMECODE
        )
        out_tc = (
            format_timecode(self._out_point, self._fps)
            if self._out_point is not None
            else NO_TIMECODE
        )
        self._timecode_label.setText(timecode)
        entry = getattr(self, "_timecode_entry", None)
        if entry is not None and not entry.hasFocus():
            entry.setText(timecode)
        self._in_out_label.setText(f"In: {in_tc}   Out: {out_tc}")
        for overlay, title in (
            (self._source_overlay, "SOURCE"),
            (self._program_overlay, "PROGRAM"),
        ):
            overlay.setText(f"{title}\n{timecode}\nIn {in_tc}  Out {out_tc}")

    def _on_append_clicked(self) -> None:
        """Ask the owner to append the current source clip (path)."""
        if self._source_path:
            self.append_to_timeline_requested.emit(str(self._source_path))

    def _on_insert_clicked(self) -> None:
        """Ask the owner to insert the marked range at the playhead."""
        if self._source_path:
            self.insert_at_playhead_requested.emit(str(self._source_path))

    def _set_in_point(self) -> None:
        """Set In point at the current position."""
        position = self._scrubber.value()
        self._in_point = position
        self.in_point_set.emit(position)
        self._update_timecode(position)

    def _set_out_point(self) -> None:
        """Set Out point at the current position, after In."""
        position = self._scrubber.value()
        if self._in_point is not None and position > self._in_point:
            self._out_point = position
            self.out_point_set.emit(position)
            self._update_timecode(position)

    def _clear_trim(self) -> None:
        """Clear trim points."""
        self._in_point = None
        self._out_point = None
        self._update_timecode(self._scrubber.value())
