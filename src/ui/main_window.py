"""MainWindow for Talib Video Studio.

Provides the central application window with a dark-themed UI, action bar,
video player viewport, and status bar. Designed so Parts 2–4 can plug in
via clear method hooks without rewriting the window structure.
"""

from __future__ import annotations

import copy
import logging
import os
import subprocess
from src.core.ffmpeg_runner import no_window_creationflags
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from typing import Any
from PySide6.QtCore import Qt, Signal, QObject, QEvent, QByteArray, QRunnable, QThreadPool
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLabel,
    QStatusBar,
    QFrame,
    QSplitter,
    QTabWidget,
    QStackedWidget,
    QDockWidget,
    QFileDialog,
    QDialog,
    QMessageBox,
    QToolBar,
    QWidgetAction,
    QComboBox,
    QMenuBar,
)

from .dialogs import show_import_dialog, show_export_dialog, show_ffmpeg_settings, show_import_files_dialog, show_import_folder_dialog
from .icons import set_theme_icon
from .theme import apply_theme
from src.app import preferences
from .panels import (
    CaptionsPanel,
    ColorPanel,
    EffectsPanel,
    ExportPanel,
    MediaBinPanel,
    EffectControlsPanel,
    MonitorPanel,
    TimelinePanel,
)
from src.core.media import get_media_info
from src.core.export_helpers import EXPORT_GUARD, merge_export_settings
from src.core.undo import TimelineState
from src.core.project_file import (
    PROJECT_EXTENSION,
    ProjectDocument,
    load_project,
    save_project as write_project,
)
from src.core.proxy import (
    ProxyManager,
    choose_proxy_resolution,
    default_proxy_dir,
    generate_proxy as _generate_proxy_file,
    needs_proxy,
    normalize_proxy,
    proxy_path_for,
)
from src.utils.packaging import user_projects_dir
from src.core.timeline_ops import frame_from_ms
from src.core.shortcuts import (
    SHORTCUTS,
    ShortcutAction,
    dispatch_shortcut,
    is_text_input_class,
    resolve_shortcut,
)
from src.core.workspace_state import (
    decode_dock_state,
    encode_dock_state,
    normalize_workspace,
)
from src.app.project import MediaClip, Project
from src.app.startup import init_effect_registry
from src.utils.ffmpeg import export_kwargs
from src.utils.ffmpeg_manager import FFmpegManager
from src.app.session import Session
from src.ui.colors import active_theme
from src.ui.preview_engine import PreviewEngine

logger = logging.getLogger(__name__)


class _ImportSignals(QObject):
    """Signals emitted by background media-probe workers."""

    probe_ready = Signal(str, object)
    probe_failed = Signal(str, str)
    bulk_progress = Signal(int, int, str)
    bulk_finished = Signal(object, int, int)


class _MediaProbeWorker(QRunnable):
    """Probe one file with ffprobe off the GUI thread."""

    def __init__(self, path, signals: _ImportSignals) -> None:
        super().__init__()
        self._path = str(path)
        self._signals = signals

    def run(self) -> None:
        try:
            info = get_media_info(self._path)
        except Exception as exc:
            self._signals.probe_failed.emit(self._path, str(exc))
            return
        self._signals.probe_ready.emit(self._path, info)


class _BulkProbeWorker(QRunnable):
    """Probe many files off the GUI thread.

    Only returns plain record dicts; the GUI thread owns every
    ``Project`` mutation when the finished signal lands.
    """

    def __init__(self, paths, existing_keys, signals: _ImportSignals) -> None:
        super().__init__()
        self._paths = list(paths or [])
        self._existing = set(existing_keys or set())
        self._signals = signals

    def run(self) -> None:
        records: list = []
        skipped = failed = 0
        seen: set = set()
        total = len(self._paths)
        for index, raw in enumerate(self._paths, 1):
            p = Path(raw)
            try:
                key = str(p.resolve())
            except Exception:
                key = str(p)
            if key in self._existing or key in seen:
                skipped += 1
                continue
            seen.add(key)
            self._signals.bulk_progress.emit(index, total, p.name)
            if not p.is_file():
                failed += 1
                continue
            try:
                info = get_media_info(str(p))
                duration = float(info.get("duration", 0) or 0)
            except Exception:
                failed += 1
                continue
            if duration <= 0:
                failed += 1
                continue
            try:
                size = p.stat().st_size
            except OSError:
                size = 0
            records.append(
                {
                    "key": key,
                    "name": p.name,
                    "path": str(p),
                    "duration": duration,
                    "resolution": str(info.get("resolution") or ""),
                    "fps": float(info.get("fps", 0) or 0),
                    "format": str(info.get("format") or p.suffix.lstrip(".")),
                    "size": size,
                    **_stream_fields(info),
                }
            )
        self._signals.bulk_finished.emit(records, skipped, failed)


class _ProxySignals(QObject):
    """Signals emitted by the background auto-proxy worker."""

    finished = Signal(str, str, bool, str)
    progress = Signal(str, str)


class _AutoProxyWorker(QRunnable):
    """Generate one H.264 proxy off the GUI thread. Never raises.

    The proxy is written only under *folder* (an absolute cache dir);
    the original media is only read. Cancellation is cooperative via
    the thread pool: ``MainWindow.closeEvent`` clears the pool and
    waits a bounded 2s, same as the import pool.
    """

    def __init__(self, source, info, signals, ffmpeg_bin="ffmpeg", folder=None, resolution=None) -> None:
        super().__init__()
        self._source = str(source)
        self._info = dict(info or {})
        self._signals = signals
        self._ffmpeg_bin = str(ffmpeg_bin or "ffmpeg")
        self._folder = Path(folder) if folder is not None else default_proxy_dir()
        self._resolution = resolution or choose_proxy_resolution(self._info)

    @property
    def source(self) -> str:
        return self._source

    @property
    def output_path(self) -> Path:
        return proxy_path_for(self._source, self._folder)

    def run(self) -> None:
        output = self.output_path
        try:
            self._signals.progress.emit(self._source, f"Generating proxy for {Path(self._source).name}…")
            if output.is_file():
                self._signals.finished.emit(self._source, str(output), True, "")
                return
            ok, message = _generate_proxy_file(
                self._source, output, self._resolution, self._ffmpeg_bin
            )
            if ok and output.is_file():
                self._signals.finished.emit(self._source, str(output), True, "")
            else:
                self._signals.finished.emit(
                    self._source, str(output), False, str(message or "Proxy generation failed")
                )
        except Exception as exc:  # Worker must never raise into the pool.
            try:
                self._signals.finished.emit(self._source, str(output), False, str(exc))
            except Exception:
                pass


def _stream_fields(info) -> dict:
    """MediaClip stream kwargs from a probed *info* dict (legacy-safe)."""
    info = info if isinstance(info, dict) else {}
    width = info.get("width") or 0
    height = info.get("height") or 0
    if not width or not height:
        res = str(info.get("resolution") or "")
        if "x" in res:
            try:
                w_text, _, h_text = res.partition("x")
                width = width or int(float(w_text))
                height = height or int(float(h_text))
            except (TypeError, ValueError):
                pass
    try:
        bit_rate = int(float(info.get("bit_rate", 0) or 0))
    except (TypeError, ValueError):
        bit_rate = 0
    return {
        "has_video": bool(info.get("has_video", True)),
        "has_audio": bool(info.get("has_audio", True)),
        "video_codec": str(info.get("video_codec") or ""),
        "audio_codec": str(info.get("audio_codec") or ""),
        "pix_fmt": str(info.get("pix_fmt") or ""),
        "bit_rate": bit_rate,
        "width": int(width or 0),
        "height": int(height or 0),
    }


def _clip_info(clip) -> dict:
    """Info dict for needs_proxy() built from a MediaClip-like object."""
    return {
        "has_video": getattr(clip, "has_video", True),
        "has_audio": getattr(clip, "has_audio", True),
        "video_codec": getattr(clip, "video_codec", "") or "",
        "audio_codec": getattr(clip, "audio_codec", "") or "",
        "pix_fmt": getattr(clip, "pix_fmt", "") or "",
        "bit_rate": getattr(clip, "bit_rate", 0) or 0,
        "width": getattr(clip, "width", 0) or 0,
        "height": getattr(clip, "height", 0) or 0,
        "resolution": getattr(clip, "resolution", "") or "",
    }


class MainWindow(QMainWindow):
    """Main application window for Talib Video Studio.

    Parameters
    ----------
    config: dict | None, optional
        Configuration dictionary. Window title is derived from
        ``config.get("APP_NAME", "Talib Video Studio")`` if provided.
    """

    cleanup_finished = Signal()

    def __init__(
        self,
        config: Optional[dict] = None,
        registry: Optional[Any] = None,
    ) -> None:
        super().__init__()
        self._config = config or {}
        self.effect_registry = (
            registry if registry is not None else init_effect_registry(self._config)
        )
        self._video_player: Optional["VideoPlayerWidget"] = None
        self._monitor_panel: Optional[MonitorPanel] = None
        self._timeline_panel: Optional[TimelinePanel] = None
        self._export_panel: Optional[ExportPanel] = None
        self._import_seq = 0
        self._import_pool = QThreadPool(self)
        self._import_pool.setMaxThreadCount(2)
        self._import_signals = _ImportSignals(self)
        self._import_signals.probe_ready.connect(self._on_import_probe_ready)
        self._import_signals.probe_failed.connect(self._on_import_probe_failed)
        self._import_signals.bulk_progress.connect(self._on_bulk_progress)
        self._import_signals.bulk_finished.connect(self._on_bulk_finished)
        self._import_pending = False
        self._import_bin_id = None
        self._proxy_pool = QThreadPool(self)
        self._proxy_pool.setMaxThreadCount(2)
        self._proxy_signals = _ProxySignals(self)
        self._proxy_signals.finished.connect(self._on_auto_proxy_finished)
        self._proxy_signals.progress.connect(self._on_auto_proxy_progress)
        self._pending_proxies: set = set()
        self._main_splitter: Optional[QSplitter] = None
        self._project = Project()
        self._session = Session()
        self._dirty = False
        self._saved_workspace: dict = {}
        self._applying_workspace = False
        self._initial_sizes_applied = False
        self._workspace_state_restored = False
        self._active_workspace: Optional[str] = "editing"
        self._syncing_subtitles = False
        self._captions_panel: Optional[CaptionsPanel] = None
        self._captions_dock = None
        self._ffmpeg_manager = FFmpegManager(config=self._config)
        self._proxy_manager = ProxyManager(
            ffmpeg_bin=self._ffmpeg_manager.resolve("ffmpeg") or "ffmpeg"
        )
        self._preview_engine = PreviewEngine(
            ffmpeg_bin=self._ffmpeg_manager.resolve("ffmpeg") or "ffmpeg",
            ffprobe_bin=self._ffmpeg_manager.resolve("ffprobe") or "ffprobe",
            fps=float(self._project.settings.get("fps", 30.0) or 30.0),
            resolution=str(self._project.settings.get("resolution", "1920x1080")),
        )
        self._setup_ui()
        self._wire_signals()
        self._install_shortcuts()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        """Build a dockable, non-linear editing workspace."""
        app_name = self._config.get("APP_NAME", "Talib Video Studio")
        self.setWindowTitle(app_name)
        self.setMinimumSize(900, 600)
        screen = QApplication.instance().primaryScreen() if QApplication.instance() else None
        if screen is not None:
            available = screen.availableGeometry()
            self.resize(
                max(900, int(available.width() * 0.88)),
                max(600, int(available.height() * 0.88)),
            )

        # ------------------------------------------------------------------
        # Toolbar and keyboard actions
        # ------------------------------------------------------------------
        self._undo_action = QAction("Undo", self)
        self._undo_action.setShortcut("Ctrl+Z")
        self._undo_action.triggered.connect(self.undo)
        self._redo_action = QAction("Redo", self)
        self._redo_action.setShortcut("Ctrl+Y")
        self._redo_action.triggered.connect(self.redo)
        self._redo_alt_action = QAction("Redo", self)
        self._redo_alt_action.setShortcut("Ctrl+Shift+Z")
        self._redo_alt_action.triggered.connect(self.redo)
        self._open_action = QAction("Open Project", self)
        self._open_action.setShortcut("Ctrl+O")
        self._open_action.triggered.connect(self.open_project)
        self._save_action = QAction("Save Project", self)
        self._save_action.setShortcut("Ctrl+S")
        self._save_action.triggered.connect(self.save_project)
        self._save_as_action = QAction("Save Project As...", self)
        self._save_as_action.setShortcut("Ctrl+Shift+S")
        self._save_as_action.triggered.connect(self.save_as_project)
        self._generate_proxy_action = QAction("Generate Proxy", self)
        self._generate_proxy_action.setToolTip(
            "Generate proxies for all imported clips"
        )
        self._generate_proxy_action.setShortcut("Ctrl+P")
        self._generate_proxy_action.triggered.connect(self.generate_proxy)
        self._use_proxies_action = QAction("Use Proxy Media", self)
        self._use_proxies_action.setCheckable(True)
        self._use_proxies_action.toggled.connect(self.toggle_proxies)
        self._configure_ffmpeg_action = QAction("Configure FFmpeg...", self)
        self._configure_ffmpeg_action.triggered.connect(self.configure_ffmpeg)
        # Premium Phase 2 icons (beside unchanged texts; also shown in menus).
        # Phase 4: tagged via set_theme_icon so a theme switch redraws them.
        set_theme_icon(self._undo_action, "undo")
        set_theme_icon(self._redo_action, "redo")
        set_theme_icon(self._redo_alt_action, "redo")
        set_theme_icon(self._open_action, "open")
        set_theme_icon(self._save_action, "save")
        set_theme_icon(self._save_as_action, "save")
        set_theme_icon(self._generate_proxy_action, "proxy")
        set_theme_icon(self._use_proxies_action, "proxy")
        set_theme_icon(self._configure_ffmpeg_action, "configure")
        for action in (
            self._undo_action,
            self._redo_action,
            self._redo_alt_action,
            self._open_action,
            self._save_action,
            self._save_as_action,
            self._generate_proxy_action,
            self._use_proxies_action,
            self._configure_ffmpeg_action,
        ):
            self.addAction(action)

        toolbar = QToolBar("Main", self)
        toolbar.setObjectName("main_toolbar")
        toolbar.setMovable(False)
        # Premium Phase 2 chrome: icon + text toolbar buttons. Action
        # texts are unchanged; the exclusive workspace switcher below
        # deliberately stays text-only (segmented look).
        toolbar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)

        def tool(text: str, slot, enabled: bool = True, icon_name=None) -> QAction:
            action = QAction(text, self)
            if icon_name:
                set_theme_icon(action, icon_name)
            action.triggered.connect(slot)
            action.setEnabled(enabled)
            toolbar.addAction(action)
            return action

        self.import_btn = tool(
            "Import Media", self.handle_import_files, icon_name="import"
        )
        toolbar.addSeparator()
        self.open_btn = self._open_action
        self.save_btn = self._save_action
        self.undo_btn = self._undo_action
        self.redo_btn = self._redo_action
        toolbar.addAction(self._open_action)
        toolbar.addAction(self._save_action)
        toolbar.addSeparator()
        toolbar.addAction(self._undo_action)
        toolbar.addAction(self._redo_action)
        toolbar.addSeparator()
        toolbar.addAction(self._generate_proxy_action)
        toolbar.addAction(self._use_proxies_action)
        toolbar.addAction(self._configure_ffmpeg_action)
        toolbar.addSeparator()
        self.export_btn = tool(
            "Export Video", self.handle_export, enabled=False, icon_name="export"
        )

        # Duplicate status widgets kept off the toolbar (Premiere-style
        # clean top bar): the file name lives in the window title/status
        # bar and the timecode in the Program Monitor. The widgets stay
        # alive (hidden, unparented from the toolbar) because existing
        # setText callers write to them; the preview-resolution combo
        # moved into the Program Monitor (assigned after it is built).
        self.file_status = QLabel("No file loaded")
        self.file_status.setObjectName("file-status")
        self.file_status.setVisible(False)
        self._timecode_label = QLabel("00:00:00:00")
        self._timecode_label.setObjectName("timecode-display")
        self._timecode_label.setVisible(False)
        self._preview_mode_combo = None  # alias of the player's combo

        # Phase 2 (Step 2.2 / D6): exclusive workspace switcher.
        toolbar.addSeparator()
        self._workspace_group = QActionGroup(self)
        self._workspace_group.setExclusive(True)
        self._workspace_actions = {}
        for ws_name, ws_label in (
            ("editing", "Editing"),
            ("color", "Color"),
            ("effects", "Effects"),
            ("audio", "Audio"),
            ("export", "Export"),
        ):
            ws_action = QAction(ws_label, self)
            ws_action.setObjectName(f"workspace-{ws_name}")
            ws_action.setCheckable(True)
            ws_action.setToolTip(f"{ws_label} workspace")
            ws_action.triggered.connect(
                lambda _checked=False, n=ws_name: self.apply_workspace_preset(n)
            )
            self._workspace_group.addAction(ws_action)
            self._workspace_actions[ws_name] = ws_action
            toolbar.addAction(ws_action)
        self._workspace_actions["editing"].setChecked(True)
        self._main_toolbar = toolbar
        self.addToolBar(toolbar)

        # ------------------------------------------------------------------
        # Central workspace: Program Monitor over Timeline
        # ------------------------------------------------------------------
        from .player import VideoPlayerWidget

        self._video_player = VideoPlayerWidget()
        self._program_monitor = self._video_player
        self._preview_mode_combo = self._video_player.preview_mode_combo
        self._video_player.preview_mode_changed.connect(self._set_preview_mode)
        self._timeline_panel = TimelinePanel(self)
        self._main_splitter = QSplitter(Qt.Vertical)
        self._main_splitter.setObjectName("workspace-splitter")
        self._main_splitter.addWidget(self._video_player)
        self._main_splitter.addWidget(self._timeline_panel)
        self._main_splitter.setStretchFactor(0, 3)
        self._main_splitter.setStretchFactor(1, 2)
        self._main_splitter.setChildrenCollapsible(False)
        # Match the 5px handle in theme.qss explicitly (workspace
        # save/restore persists sizes, not handle width).
        self._main_splitter.setHandleWidth(5)
        # Initial Program/Timeline share: setSizes is normalized, so the
        # 3:2 ratio matches the stretch factors above (60/40, Premiere-like
        # monitor-over-timeline) instead of Qt's size-hint split (40/60).
        self._main_splitter.setSizes([3, 2])
        self._video_player.setMinimumSize(320, 180)
        self._timeline_panel.setMinimumHeight(180)
        self.setCentralWidget(self._main_splitter)

        # ------------------------------------------------------------------
        # Docked panels
        # ------------------------------------------------------------------
        def dock(title: str, name: str, widget: QWidget, area) -> QDockWidget:
            widget_dock = QDockWidget(title, self)
            widget_dock.setObjectName(name)
            widget_dock.setWidget(widget)
            widget_dock.setFeatures(
                QDockWidget.DockWidgetMovable
                | QDockWidget.DockWidgetFloatable
                | QDockWidget.DockWidgetClosable
            )
            widget_dock.setMinimumWidth(220)
            widget_dock.setMaximumWidth(640)
            widget_dock.setToolTip(f"{title} panel — drag to dock, double-click title to float")
            self.addDockWidget(area, widget_dock)
            return widget_dock

        self._applying_workspace = True
        # Premiere 3-top + 2-bottom arrangement: top row = Source
        # Monitor (left) | Program Monitor (center) | Effect Controls
        # (right, own dock tabified with Color/Export); bottom row =
        # Project / Media Bin (left, + Effects tab) | Timeline
        # (center).
        self._monitor_panel = MonitorPanel(self, mode="source")
        self._source_monitor_dock = dock(
            "Source Monitor", "source_monitor_dock", self._monitor_panel,
            Qt.LeftDockWidgetArea,
        )
        self._media_bin_panel = MediaBinPanel(self)
        self._media_bin_dock = dock(
            "Project / Media Bin", "media_bin_dock", self._media_bin_panel,
            Qt.LeftDockWidgetArea,
        )
        self.splitDockWidget(
            self._source_monitor_dock, self._media_bin_dock, Qt.Vertical
        )
        self._properties_panel = EffectControlsPanel(self)
        self._properties_dock = dock(
            "Effect Controls", "properties_dock", self._properties_panel,
            Qt.RightDockWidgetArea,
        )
        self._effects_panel = EffectsPanel(self)
        self._effects_dock = dock(
            "Effects", "effects_dock", self._effects_panel,
            Qt.LeftDockWidgetArea,
        )
        self.tabifyDockWidget(self._media_bin_dock, self._effects_dock)
        self._captions_panel = CaptionsPanel(self)
        self._captions_dock = dock(
            "Captions / Subtitles", "captions_dock", self._captions_panel,
            Qt.LeftDockWidgetArea,
        )
        self.tabifyDockWidget(self._effects_dock, self._captions_dock)

        self._color_panel = ColorPanel(self)
        self._color_dock = dock(
            "Color", "color_dock", self._color_panel, Qt.RightDockWidgetArea,
        )
        self._export_panel = ExportPanel(self)
        self._export_dock = dock(
            "Export", "export_dock", self._export_panel, Qt.RightDockWidgetArea,
        )
        self.tabifyDockWidget(self._properties_dock, self._color_dock)
        self.tabifyDockWidget(self._color_dock, self._export_dock)
        self._source_monitor_dock.raise_()
        self._media_bin_dock.raise_()
        self._properties_dock.raise_()
        # Editing workspace (default): right Color/Export column stays
        # closed so the Program Monitor gets the full center width and
        # Color Grade is not duplicated (Effect Controls also has it).

        if hasattr(self, "resizeDocks"):
            self.resizeDocks(
                [self._source_monitor_dock, self._properties_dock],
                [460, 300],
                Qt.Horizontal,
            )
            self.resizeDocks(
                [self._source_monitor_dock, self._media_bin_dock],
                [280, 480],
                Qt.Vertical,
            )
        # D6: any manual dock change drops the named-workspace state.
        for _dock in (
            self._media_bin_dock,
            self._source_monitor_dock,
            self._effects_dock,
            self._captions_dock,
            self._properties_dock,
            self._color_dock,
            self._export_dock,
        ):
            _dock.visibilityChanged.connect(self._on_dock_visibility_changed)
            _dock.dockLocationChanged.connect(self._on_dock_location_changed)
        self._applying_workspace = False
        self._set_active_workspace("editing")
        # Fresh launch = Editing preset: right column closed (see the
        # preset definition). Guarded so the intermediate state (one
        # dock still visible) does not drop the name to custom.
        self._applying_workspace = True
        try:
            self._color_dock.setVisible(False)
            self._export_dock.setVisible(False)
        finally:
            self._applying_workspace = False

        self._build_menu_bar()

        # Bottom status bar
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Ready")
        self._dirty_label = QLabel("Saved")
        self._dirty_label.setObjectName("dirty-status")
        self.status_bar.addPermanentWidget(self._dirty_label)
        self._timeline_status_label = QLabel("Timeline: empty")
        self._timeline_status_label.setObjectName("timeline-status")
        self.status_bar.addPermanentWidget(self._timeline_status_label)
        self._ffmpeg_status_label = QLabel()
        self._ffmpeg_status_label.setObjectName("ffmpeg-status")
        self.status_bar.addPermanentWidget(self._ffmpeg_status_label)
        self._refresh_ffmpeg_status()

    def _build_menu_bar(self) -> None:
        """Build application menus with panel visibility and workspace tools."""
        menu_bar: QMenuBar = self.menuBar()
        menu_bar.setObjectName("main_menu_bar")

        def item(menu, text: str, slot) -> QAction:
            action = QAction(text, self)
            action.triggered.connect(slot)
            menu.addAction(action)
            return action

        file_menu = menu_bar.addMenu("File")
        file_menu.addAction(self.import_btn)
        item(
            file_menu,
            "Import Media and Append to Timeline…",
            self._handle_import_append,
        )
        item(file_menu, "Import Folder…", self.handle_import_folder)
        file_menu.addAction(self._open_action)
        file_menu.addAction(self._save_action)
        file_menu.addAction(self._save_as_action)
        file_menu.addSeparator()
        file_menu.addAction(self._generate_proxy_action)
        file_menu.addAction(self._use_proxies_action)
        file_menu.addSeparator()
        file_menu.addAction(self._configure_ffmpeg_action)
        file_menu.addSeparator()
        file_menu.addAction(self.export_btn)

        edit_menu = menu_bar.addMenu("Edit")
        edit_menu.addAction(self._undo_action)
        edit_menu.addAction(self._redo_alt_action)
        edit_menu.addSeparator()
        # Shortcut keys stay in the global event filter so they never fire while typing.
        item(edit_menu, "Copy  (Ctrl+C)", self._shortcut_copy)
        item(edit_menu, "Paste  (Ctrl+V)", self._shortcut_paste)
        item(edit_menu, "Duplicate  (Ctrl+D)", self._shortcut_duplicate)
        item(edit_menu, "Delete  (Del)", self._shortcut_delete)
        edit_menu.addSeparator()
        item(edit_menu, "Add Marker  (M)", self._shortcut_add_marker)
        item(edit_menu, "Next Marker  (Shift+M)", self._shortcut_next_marker)
        item(edit_menu, "Previous Marker  (Ctrl+M)", self._shortcut_previous_marker)

        view_menu = menu_bar.addMenu("View")
        self._panel_actions = {}
        panels = (
            ("Project / Media Bin", self._media_bin_dock),
            ("Source Monitor", self._source_monitor_dock),
            ("Effects", self._effects_dock),
            ("Captions / Subtitles", self._captions_dock),
            ("Effect Controls", self._properties_dock),
            ("Color", self._color_dock),
            ("Export", self._export_dock),
        )
        for title, dock in panels:
            action = QAction(title, self)
            action.setCheckable(True)
            action.setChecked(not dock.isHidden())
            action.toggled.connect(
                lambda visible, target=dock: self._set_panel_visible(
                    target, visible
                )
            )
            dock.visibilityChanged.connect(
                lambda _visible, source=action, target=dock: (
                    self._sync_panel_action(source, target)
                )
            )
            view_menu.addAction(action)
            self._panel_actions[dock.objectName()] = action

        # Phase 4: exclusive Dark/Light theme switcher (dark is default).
        # Dock objectNames, tab groups and presets are unaffected.
        theme_menu = view_menu.addMenu("Theme")
        self._theme_group = QActionGroup(self)
        self._theme_group.setExclusive(True)
        self._theme_actions = {}
        for theme_name, theme_label in (
            ("dark", "Dark Theme"),
            ("light", "Light Theme"),
        ):
            theme_action = QAction(theme_label, self)
            theme_action.setObjectName(f"theme-{theme_name}")
            theme_action.setCheckable(True)
            theme_action.setChecked(active_theme() == theme_name)
            theme_action.triggered.connect(
                lambda _checked=False, n=theme_name: self.set_theme(n)
            )
            self._theme_group.addAction(theme_action)
            self._theme_actions[theme_name] = theme_action
            theme_menu.addAction(theme_action)

        workspace_menu = menu_bar.addMenu("Workspace")
        item(workspace_menu, "Save Workspace", self.save_workspace)
        item(workspace_menu, "Restore Workspace", self.restore_workspace)
        item(workspace_menu, "Reset to Default", self.reset_workspace)

        help_menu = menu_bar.addMenu("Help")
        item(help_menu, "Keyboard Shortcuts", self.show_keyboard_shortcuts)
        item(help_menu, "About Talib Video Studio", self.show_about)

    def set_theme(self, name: str) -> bool:
        """Switch the UI theme live and persist it for the next launch."""
        if not apply_theme(QApplication.instance(), name):
            return False
        if hasattr(self, "_session"):
            self._session.ui_preferences["theme"] = name
        preferences.save_theme(name)
        action = getattr(self, "_theme_actions", {}).get(name)
        if action is not None:
            action.setChecked(True)
        return True

    def show_about(self) -> None:
        """Show application version and environment info."""
        from src import __version__ as app_version

        QMessageBox.about(
            self,
            "About Talib Video Studio",
            f"Talib Video Studio {app_version}\n"
            "Professional non-linear video editor.\n"
            "FFmpeg-based export engine.\n"
            "Not production-ready; see release checklist.",
        )

    def _encode_state(self, state) -> str:
        return encode_dock_state(bytes(state))

    def _decode_state(self, value: str):
        raw = decode_dock_state(value)
        return None if raw is None else QByteArray(raw)

    # Phase 2 (Step 2.2 / D6): named workspace presets. ``visible`` is
    # the set of dock objectNames shown, ``raise`` lists docks to raise
    # in order (last raise wins per tab group), ``splitter_frac`` is the
    # Program/Timeline share of the central vertical splitter, and
    # ``dock_sizes`` optionally resizes the left/right dock columns.
    WORKSPACE_PRESETS = {
        "editing": {
            "visible": {
                "media_bin_dock", "source_monitor_dock", "effects_dock",
                "captions_dock", "properties_dock",
            },
            "raise": ["source_monitor_dock", "media_bin_dock", "properties_dock"],
            "splitter_frac": 0.6,
            "meter_expanded": False,
            "dock_sizes": ([460, 300], Qt.Horizontal),
        },
        "color": {
            "visible": {
                "media_bin_dock", "properties_dock", "color_dock", "export_dock",
            },
            "raise": ["color_dock"],
            "splitter_frac": 0.55,
            "meter_expanded": False,
            "dock_sizes": ([260, 420], Qt.Horizontal),
        },
        "effects": {
            "visible": {
                "media_bin_dock", "source_monitor_dock", "effects_dock",
                "captions_dock", "properties_dock", "color_dock", "export_dock",
            },
            "raise": ["properties_dock", "effects_dock", "color_dock"],
            "splitter_frac": 0.58,
            "meter_expanded": False,
            "dock_sizes": ([340, 280], Qt.Horizontal),
        },
        "audio": {
            "visible": {
                "media_bin_dock", "source_monitor_dock", "effects_dock",
                "properties_dock", "color_dock", "export_dock",
            },
            "raise": ["source_monitor_dock", "media_bin_dock"],
            "splitter_frac": 0.42,
            "meter_expanded": True,
            "dock_sizes": ([320, 300], Qt.Horizontal),
        },
        "export": {
            "visible": {
                "media_bin_dock", "source_monitor_dock", "color_dock", "export_dock",
            },
            "raise": ["export_dock"],
            "splitter_frac": 0.57,
            "meter_expanded": False,
            "dock_sizes": ([280, 400], Qt.Horizontal),
        },
    }

    def _all_docks(self):
        return (
            self._media_bin_dock,
            self._source_monitor_dock,
            self._effects_dock,
            self._captions_dock,
            self._properties_dock,
            self._color_dock,
            self._export_dock,
        )

    def _set_active_workspace(self, name: Optional[str]) -> None:
        """Record the active named workspace and sync switcher checks."""
        self._active_workspace = name
        for ws_name, action in getattr(self, "_workspace_actions", {}).items():
            action.blockSignals(True)
            action.setChecked(ws_name == name)
            action.blockSignals(False)

    def _on_dock_visibility_changed(self, _visible: bool = True) -> None:
        """Hide/show diverging from the active preset makes it custom (D6).

        Comparing against the preset map (rather than clearing on any
        event) keeps the name through Qt-internal visibility flips such
        as the first window show, while a genuine manual hide/show —
        diverging from the preset — still drops to custom.
        """
        if getattr(self, "_applying_workspace", False):
            return
        active = self._active_workspace
        if active is None:
            return
        preset = self.WORKSPACE_PRESETS.get(active)
        if preset is None:
            self._set_active_workspace(None)
            return
        expected = preset["visible"]
        for dock in self._all_docks():
            if (dock.objectName() in expected) == dock.isHidden():
                self._set_active_workspace(None)
                return

    def _on_dock_location_changed(self, *_args) -> None:
        """Dragging a dock to another area makes the layout custom (D6)."""
        if getattr(self, "_applying_workspace", False):
            return
        if self._active_workspace is not None:
            self._set_active_workspace(None)

    def apply_workspace_preset(self, name: str) -> bool:
        """Apply a named workspace preset (Step 2.2); unknown names fail."""
        preset = self.WORKSPACE_PRESETS.get(str(name))
        if preset is None:
            return False
        self._applying_workspace = True
        try:
            # Premiere 3-top layout: Effect Controls lives in its own
            # right dock, tabified with Color/Export. Re-home it there
            # when an older saved state left it tabified with the
            # Source Monitor on the left, so every preset (and the
            # Editing restore) lands on the same arrangement.
            props_dock = self._properties_dock
            if self.dockWidgetArea(props_dock) != Qt.RightDockWidgetArea:
                self.addDockWidget(Qt.RightDockWidgetArea, props_dock)
            visible = preset["visible"]
            for dock in self._all_docks():
                dock.setVisible(dock.objectName() in visible)
            # (After the visible loop: Qt reports [] for hidden tab
            # members, so membership checks are only meaningful once
            # this preset's visibility is applied.)
            if self._color_dock not in self.tabifiedDockWidgets(props_dock):
                self.tabifyDockWidget(props_dock, self._color_dock)
            if self._export_dock not in self.tabifiedDockWidgets(self._color_dock):
                self.tabifyDockWidget(self._color_dock, self._export_dock)
            for dock_name in preset["raise"]:
                dock = self.findChild(QDockWidget, dock_name)
                if dock is not None:
                    dock.raise_()
            dock_sizes = preset.get("dock_sizes")
            if dock_sizes:
                names, orientation = dock_sizes
                # Horizontal sizes address the left/right columns; the
                # right column is whichever right-group dock this
                # preset raises (Effect Controls in Editing, Color in
                # Color, Export in Export).
                right_dock = self._color_dock
                for dock_name in preset.get("raise", []):
                    if dock_name in (
                        "properties_dock", "color_dock", "export_dock",
                    ):
                        found = self.findChild(QDockWidget, dock_name)
                        if found is not None:
                            right_dock = found
                            break
                columns = [self._source_monitor_dock, right_dock]
                self.resizeDocks(columns, list(names), orientation)
            total = self._main_splitter.height()
            if total > 0:
                frac = float(preset.get("splitter_frac", 0.6))
                top = max(1, int(round(total * frac)))
                self._main_splitter.setSizes([top, max(1, total - top)])
            if self._timeline_panel is not None:
                self._timeline_panel.set_audio_meter_expanded(
                    bool(preset.get("meter_expanded", False))
                )
            self._set_active_workspace(str(name))
        finally:
            self._applying_workspace = False
        self._sync_panel_actions()
        self.status_bar.showMessage(
            f"Workspace: {str(name).capitalize()}", 2000
        )
        return True

    def showEvent(self, event) -> None:
        """Apply the default monitor/timeline proportions once laid out.

        QSplitter's initial sizes come from the children's size hints
        (timeline over monitor), so the Premiere-like 60/40 split is set
        here, after the widget has a real size. A restored workspace or
        preset applied earlier wins.
        """
        super().showEvent(event)
        if getattr(self, "_initial_sizes_applied", False):
            return
        self._initial_sizes_applied = True
        if getattr(self, "_workspace_state_restored", False):
            return
        total = self._main_splitter.height() if self._main_splitter else 0
        if total > 0:
            top = max(1, int(round(total * 0.6)))
            self._main_splitter.setSizes([top, max(1, total - top)])

    def workspace_state(self) -> dict:
        """Return the current dock/window layout for project persistence."""
        return {
            "docks": self._encode_state(self.saveState()),
            "splitter": list(self._main_splitter.sizes()),
            "panels": {
                dock.objectName(): not dock.isHidden()
                for dock in self._all_docks()
            },
            "workspace": self._active_workspace,
        }

    def apply_workspace_state(self, state: dict) -> bool:
        """Restore a saved dock/window layout, ignoring malformed values."""
        payload = normalize_workspace(state)
        if not payload:
            return False
        self._applying_workspace = True
        try:
            docks = self._decode_state(payload.get("docks", ""))
            if docks is not None:
                self.restoreState(docks)
            splitter = payload.get("splitter")
            if splitter is not None:
                try:
                    self._main_splitter.setSizes([int(value) for value in splitter])
                except (TypeError, ValueError):
                    pass
            for name, visible in payload.get("panels", {}).items():
                dock = self.findChild(QDockWidget, str(name))
                if dock is not None:
                    dock.setVisible(bool(visible))
            # The saved dock state is authoritative; only the active
            # preset NAME is carried over (tolerant read, D6).
            self._workspace_state_restored = True
            saved_workspace = payload.get("workspace")
            if isinstance(saved_workspace, str) and saved_workspace in self.WORKSPACE_PRESETS:
                self._set_active_workspace(saved_workspace)
                if self._timeline_panel is not None:
                    self._timeline_panel.set_audio_meter_expanded(
                        bool(
                            self.WORKSPACE_PRESETS[saved_workspace].get(
                                "meter_expanded", False
                            )
                        )
                    )
            else:
                self._set_active_workspace(None)
        finally:
            self._applying_workspace = False
        self._sync_panel_actions()
        return True

    def _set_panel_visible(self, dock: QDockWidget, visible: bool) -> None:
        """Show or hide a dock panel, raising it when shown."""
        if visible:
            dock.show()
            dock.raise_()
        else:
            dock.hide()

    def _sync_panel_action(self, action: QAction, dock: QDockWidget) -> None:
        """Reflect a dock's own visibility change back into its menu action."""
        action.blockSignals(True)
        action.setChecked(not dock.isHidden())
        action.blockSignals(False)

    def _sync_panel_actions(self) -> None:
        for name, action in getattr(self, "_panel_actions", {}).items():
            dock = self.findChild(QDockWidget, name)
            if dock is not None:
                action.blockSignals(True)
                action.setChecked(not dock.isHidden())
                action.blockSignals(False)

    def save_workspace(self) -> bool:
        """Remember the current workspace for this session."""
        self._saved_workspace = self.workspace_state()
        self._session.ui_preferences["workspace"] = self._saved_workspace
        self.status_bar.showMessage("Workspace saved", 2000)
        return True

    def restore_workspace(self) -> bool:
        """Restore the workspace saved in this session, if any."""
        state = (
            self._saved_workspace
            or self._session.ui_preferences.get("workspace")
            or {}
        )
        if not state:
            self.status_bar.showMessage("No saved workspace", 2000)
            return False
        self.apply_workspace_state(state)
        self.status_bar.showMessage("Workspace restored", 2000)
        return True

    def reset_workspace(self) -> bool:
        """Return docks to the default editing arrangement (Step 2.1)."""
        applied = self.apply_workspace_preset("editing")
        if applied:
            self.status_bar.showMessage("Workspace reset", 2000)
        return applied

    def show_keyboard_shortcuts(self) -> None:
        lines = [
            f"{action.key}: {action.description}" for action in SHORTCUTS
        ]
        QMessageBox.information(
            self,
            "Keyboard Shortcuts",
            "\n".join(lines),
        )

    def mark_dirty(self, *_args) -> None:
        """Flag unsaved changes and reflect them in the title/status bar."""
        if self._dirty:
            return
        self._dirty = True
        label = getattr(self, "_dirty_label", None)
        if label is not None:
            label.setText("Unsaved changes")
        base = self._title_name()
        self.setWindowTitle(f"*{base} — Talib Video Studio")

    def _title_name(self) -> str:
        """Display name for the window title: the saved file's name
        (``<stem>.tvs``) once the project has a path, else the project name."""
        path = getattr(getattr(self, "_session", None), "project_path", None)
        if path:
            return Path(path).name
        return self._project.name or "Untitled Project"

    def clear_dirty(self) -> None:
        label = getattr(self, "_dirty_label", None)
        if label is not None:
            label.setText("Saved")
        self._dirty = False
        self.setWindowTitle(f"{self._title_name()} — Talib Video Studio")

    def update_timeline_status(self) -> None:
        label = getattr(self, "_timeline_status_label", None)
        panel = getattr(self, "_timeline_panel", None)
        if label is None or panel is None:
            return
        count = panel.clip_count()
        text = "Timeline: empty" if count == 0 else f"Timeline: {count} clip(s)"
        label.setText(text)

    # ------------------------------------------------------------------
    # FFmpeg configuration
    # ------------------------------------------------------------------

    def _refresh_ffmpeg_status(self) -> None:
        """Show detected FFmpeg versions (or the reason they are missing)."""
        if self._ffmpeg_status_label is None:
            return
        status = self._ffmpeg_manager.detect()
        text = (
            f"FFmpeg: {status.ffmpeg.version or 'missing'}"
            f"  |  ffprobe: {status.ffprobe.version or 'missing'}"
        )
        self._ffmpeg_status_label.setText(text)
        self._ffmpeg_status_label.setProperty(
            "ffmpegState", "ok" if status.ok else "missing"
        )
        style = self._ffmpeg_status_label.style()
        style.unpolish(self._ffmpeg_status_label)
        style.polish(self._ffmpeg_status_label)
        self._ffmpeg_status_label.update()

    def configure_ffmpeg(self) -> None:
        """Open the FFmpeg settings dialog and refresh dependent components."""
        if show_ffmpeg_settings(self._ffmpeg_manager, self):
            paths = self._ffmpeg_manager.as_config()
            self._config.update(paths)
            ffmpeg_bin = self._ffmpeg_manager.resolve("ffmpeg") or "ffmpeg"
            self._proxy_manager.ffmpeg_bin = ffmpeg_bin
            self._preview_engine.set_bins(
                ffmpeg_bin,
                self._ffmpeg_manager.resolve("ffprobe") or "ffprobe",
            )
            if self._monitor_panel is not None:
                self._monitor_panel.set_ffmpeg_bins(
                    ffmpeg_bin,
                    self._ffmpeg_manager.resolve("ffprobe") or "ffprobe",
                )
            if self._timeline_panel is not None:
                self._timeline_panel.set_asset_bins(
                    ffmpeg_bin,
                    self._ffmpeg_manager.resolve("ffprobe") or "ffprobe",
                )
            if self._export_panel is not None:
                settings = self._export_panel.current_settings()
                settings["ffmpeg_path"] = ffmpeg_bin
                self._export_panel.set_export_settings(settings)
            self._refresh_ffmpeg_status()
            status = self._ffmpeg_manager.validate()
            self.status_bar.showMessage(
                status or "FFmpeg configured and verified.", 5000
            )

    # ------------------------------------------------------------------
    # Signal wiring
    # ------------------------------------------------------------------

    def _wire_signals(self) -> None:
        """Connect monitor playback/scrub to the timeline playhead (two-way)."""
        if self._monitor_panel is None or self._timeline_panel is None:
            return
        self._monitor_panel.playhead_position.connect(
            self._timeline_panel.set_playhead
        )
        self._timeline_panel.playhead_moved.connect(
            self._monitor_panel.set_position
        )
        self._timeline_panel.playhead_moved.connect(self._update_timecode)
        self._timeline_panel.playhead_moved.connect(self._sync_program_preview)
        self._timeline_panel.playhead_moved.connect(
            self._properties_panel.set_playhead_ms
        )
        if self._captions_panel is not None:
            self._timeline_panel.playhead_moved.connect(
                self._captions_panel.set_playhead_ms
            )
            self._captions_panel.cues_changed.connect(self._on_captions_changed)
        self._timeline_panel.subtitles_changed.connect(
            self._on_timeline_subtitles_changed
        )
        self._timeline_panel.set_fps(self._project.settings.get("fps", 30))
        self._timeline_panel.set_asset_bins(
            self._ffmpeg_manager.resolve("ffmpeg") or "ffmpeg",
            self._ffmpeg_manager.resolve("ffprobe") or "ffprobe",
        )
        self._preview_engine.set_state_provider(self._sequence_export_data)
        self._preview_engine.set_project(
            float(self._project.settings.get("fps", 30.0) or 30.0),
            str(self._project.settings.get("resolution", "1920x1080")),
        )
        self._preview_engine.set_bins(
            self._ffmpeg_manager.resolve("ffmpeg") or "ffmpeg",
            self._ffmpeg_manager.resolve("ffprobe") or "ffprobe",
        )
        self._monitor_panel.set_ffmpeg_bins(
            self._ffmpeg_manager.resolve("ffmpeg") or "ffmpeg",
            self._ffmpeg_manager.resolve("ffprobe") or "ffprobe",
        )
        if self._video_player is not None:
            self._video_player.set_preview_engine(self._preview_engine)
            self._preview_engine.frame_ready.connect(
                self._video_player.show_preview_frame
            )
        self._preview_engine.position_changed.connect(self._on_engine_position)
        # Auto preview mode (4K/1080p scaling) lives in the engine; keep
        # the Program Monitor combo mirroring the effective mode.
        self._preview_engine.mode_changed.connect(self._sync_preview_mode_combo)
        self._sync_preview_mode_combo(self._preview_engine.mode)
        # Phase 2 (Step 2.4): live PCM peaks drive the timeline meter
        # while previewing; the static playhead reading resumes on stop.
        self._preview_engine.audio_level_changed.connect(
            self._timeline_panel.audio_meter.set_live_levels
        )
        self._preview_engine.playing_changed.connect(
            self._timeline_panel.set_audio_meter_live
        )
        self._preview_engine.error.connect(
            lambda message: self.status_bar.showMessage(
                f"Preview error: {message}", 5000
            )
        )
        for signal in (
            self._timeline_panel.clip_added,
            self._timeline_panel.clip_moved,
            self._timeline_panel.clip_trimmed,
            self._timeline_panel.clip_razored,
            self._timeline_panel.clip_removed,
            self._timeline_panel.transition_added,
            self._timeline_panel.transition_removed,
            self._timeline_panel.track_mute_changed,
            self._timeline_panel.track_solo_changed,
            self._timeline_panel.track_visibility_changed,
            self._timeline_panel.undo_state_changed,
        ):
            signal.connect(self._refresh_preview_after_edit)
            signal.connect(self.mark_dirty)
        self._timeline_panel.track_lock_changed.connect(self.mark_dirty)
        self._color_panel.grade_changed.connect(self.mark_dirty)
        self._color_panel.lut_path_changed.connect(self.mark_dirty)
        if self._video_player is not None and hasattr(
            self._video_player, "trim_changed"
        ):
            self._video_player.trim_changed.connect(self._on_trim_changed)
        self._timeline_panel.clip_selected.connect(self._properties_panel.set_clip)
        self._timeline_panel.clip_trimmed.connect(
            lambda data, _start, _end: self._properties_panel.set_clip(data)
        )
        self._timeline_panel.clip_title_changed.connect(
            self._refresh_preview_after_edit
        )
        self._timeline_panel.clip_title_changed.connect(self.mark_dirty)
        self._timeline_panel.clip_title_changed.connect(
            lambda data: self._properties_panel.set_clip(data)
        )
        self._monitor_panel.in_point_set.connect(
            lambda ms: self.status_bar.showMessage(f"In point: {ms} ms", 3000)
        )
        self._monitor_panel.out_point_set.connect(
            lambda ms: self.status_bar.showMessage(f"Out point: {ms} ms", 3000)
        )
        # Phase 3: mirror Source Monitor trim onto the timeline ruler band
        # and surface monitor messages (invalid timecode entry, ...).
        self._monitor_panel.in_point_set.connect(
            lambda _ms: self._timeline_panel.set_in_out_range(
                *self._monitor_panel.in_out_range()
            )
        )
        self._monitor_panel.out_point_set.connect(
            lambda _ms: self._timeline_panel.set_in_out_range(
                *self._monitor_panel.in_out_range()
            )
        )
        self._monitor_panel.message_requested.connect(
            lambda message: self.status_bar.showMessage(message, 4000)
        )
        self._monitor_panel.append_to_timeline_requested.connect(
            self._on_source_append_requested
        )
        self._monitor_panel.insert_at_playhead_requested.connect(
            self._on_source_insert_requested
        )
        if self._video_player is not None and hasattr(
            self._video_player, "message_requested"
        ):
            self._video_player.message_requested.connect(
                lambda message: self.status_bar.showMessage(message, 4000)
            )
        self._timeline_panel.track_target_changed.connect(
            lambda kind, idx: self.status_bar.showMessage(
                (
                    f"{'Video' if kind == 'video' else 'Audio'} target off "
                    "(bin only)"
                    if idx < 0
                    else f"{'Video' if kind == 'video' else 'Audio'} target: "
                    f"track {idx + 1}"
                ),
                4000,
            )
        )
        self._timeline_panel.track_target_changed.connect(self.mark_dirty)
        self._timeline_panel.clip_razored.connect(
            lambda _old_id, parts: self.status_bar.showMessage(
                f"Split clip into {len(parts)} parts", 3000
            )
        )
        self._timeline_panel.transition_added.connect(
            lambda data: self.status_bar.showMessage(
                f"{data['kind']} added ({data['duration_ms']} ms)", 3000
            )
        )
        self._timeline_panel.undo_state_changed.connect(
            self._on_history_changed
        )
        if self._export_panel is not None:
            self._export_panel.proxy_requested.connect(self.generate_proxy)
            self._export_panel.set_ffmpeg_manager(self._ffmpeg_manager)
            self._export_panel.set_proxy_manager(self._proxy_manager)
            self._export_panel.set_sequence_provider(self._sequence_export_data)
            self._export_panel.export_settings_changed.connect(
                self._refresh_preview_after_edit
            )
            self._export_panel.export_settings_changed.connect(self.mark_dirty)
            self._export_panel.export_completed.connect(
                lambda ok, message: self.status_bar.showMessage(
                    message if not ok else "Export complete: " + message, 5000
                )
            )
            self._export_panel.export_started.connect(self._on_export_started)
            self._export_panel.export_completed.connect(
                self._on_export_completed
            )
        self._media_bin_panel.clip_selected.connect(self._on_media_selected)
        # Step 3 bins: panel emits intent, MainWindow mutates the Project.
        self._media_bin_panel.bin_created.connect(self._on_bin_created)
        self._media_bin_panel.rename_bin_requested.connect(
            self._on_bin_rename_requested
        )
        self._media_bin_panel.delete_bin_requested.connect(
            self._on_bin_delete_requested
        )
        self._media_bin_panel.move_clips_requested.connect(
            self._on_move_clips_to_bin
        )
        # Step 4 bulk: remove from project / generate proxies for selection.
        self._media_bin_panel.remove_clips_requested.connect(
            self._on_remove_clips_requested
        )
        self._media_bin_panel.proxy_clips_requested.connect(
            self._on_proxy_clips_requested
        )
        self._media_bin_panel.add_clips_to_timeline_requested.connect(
            self._on_add_clips_to_timeline_requested
        )
        # Step 5 clip menu: rename (display name) / reveal in Explorer.
        self._media_bin_panel.rename_clip_requested.connect(
            self._on_rename_clip_requested
        )
        self._media_bin_panel.reveal_clip_requested.connect(
            self._on_reveal_clip_requested
        )
        self._effects_panel.effect_requested.connect(self._focus_panel)
        # Phase W2: Effects-panel transitions apply to the selected
        # clip's junction; panel controls mirror the stored transition.
        self._effects_panel.transition_apply_requested.connect(
            self._on_transition_apply
        )
        self._effects_panel.transition_clear_requested.connect(
            self._on_transition_clear
        )
        self._timeline_panel.clip_selected.connect(
            lambda _data: self._refresh_transition_panel()
        )
        self._timeline_panel.transition_added.connect(
            lambda _data: self._refresh_transition_panel()
        )
        self._timeline_panel.transition_removed.connect(
            lambda _data: self._refresh_transition_panel()
        )
        self._properties_panel.properties_changed.connect(
            self._apply_clip_properties
        )
        self._color_panel.grade_changed.connect(self._apply_grade)
        self._color_panel.lut_path_changed.connect(self._apply_lut_path)
        self._color_panel.set_grade(
            self._export_panel.grade_settings() if self._export_panel else {}
        )
        self._color_panel.set_lut_path(
            self._export_panel.current_settings().get("lut_path")
            if self._export_panel
            else None
        )

    def _refresh_transition_panel(self) -> None:
        """Mirror the selected junction's transition in Effects panel."""
        if self._timeline_panel is None or self._effects_panel is None:
            return
        pair = self._timeline_panel.transition_pair_for_selection()
        if pair is None:
            return
        existing = self._timeline_panel.transition_for_pair(
            pair[0], pair[1]
        )
        if existing is not None:
            self._effects_panel.set_transition_settings(
                existing.get("kind"), existing.get("duration_ms")
            )
        else:
            self._effects_panel.set_transition_settings(None)

    def _on_transition_apply(self, kind: str, duration_ms: int) -> None:
        """Apply/clear the W2 transition at the selected junction."""
        if self._timeline_panel is None:
            return
        pair = self._timeline_panel.transition_pair_for_selection()
        if pair is None:
            self.status_bar.showMessage(
                "Select a clip with a same-track neighbour to "
                "add a transition",
                4000,
            )
            return
        if not kind:
            removed = self._timeline_panel.remove_transition(
                pair[0], pair[1]
            )
            self.status_bar.showMessage(
                "Transition cleared"
                if removed is not None
                else "No transition at this junction",
                3000,
            )
            self._refresh_transition_panel()
            return
        data = self._timeline_panel.set_transition(
            pair[0], pair[1], kind, int(duration_ms)
        )
        if data is None:
            self.status_bar.showMessage(
                "Could not apply transition: clips must share an "
                "unlocked track",
                4000,
            )
        else:
            self.status_bar.showMessage(
                f"Transition {data['kind']} ({data['duration_ms']} ms)",
                3000,
            )
        self._refresh_transition_panel()

    def _on_transition_clear(self) -> None:
        self._on_transition_apply("", 0)

    def _sequence_export_data(self) -> Optional[dict]:
        """Return the live timeline as sequence-renderer input."""
        if self._timeline_panel is None:
            return None
        state = self._timeline_panel.snapshot()
        if not state.clips:
            return None
        settings = (
            self._export_panel.current_settings()
            if self._export_panel is not None
            else {}
        )
        clips = []
        for data in state.clips:
            clip = dict(data)
            # Preview must honour "Use Proxy Media" too: resolve each clip
            # to its proxy file when enabled and present. The proxy path
            # is part of the engine's cache revision, so toggling proxies
            # invalidates stale frames automatically. Export already
            # resolved proxies in the export panel; preview never did,
            # which made 4K seeks stay slow with proxies on.
            path = clip.get("path")
            if path and self._proxy_manager is not None:
                clip["path"] = str(self._proxy_manager.resolve(str(path)))
            clips.append(clip)
        data = {
            "clips": clips,
            "transitions": [dict(data) for data in state.transitions],
            "muted_tracks": list(state.muted_tracks),
            "solo_tracks": list(state.solo_tracks),
            "hidden_tracks": list(getattr(state, "hidden_tracks", []) or []),
            "track_types": dict(enumerate(self._timeline_panel._track_types)),
            "fps": self._project.settings.get("fps", 30),
            "resolution": self._project.settings.get("resolution", "1920x1080"),
            "defaults": export_kwargs(settings) if settings else {},
            "subtitles": copy.deepcopy(getattr(state, "subtitles", []) or []),
        }
        # Export range (Set In/Set Out on the program monitor). The
        # preview engine ignores these keys; the export panel reads
        # them so timeline exports render only [range_in, range_out).
        # A live trim wins; otherwise fall back to the range saved in
        # the project. The live trim is also mirrored into the panel
        # settings so it persists with the project.
        range_in_ms = range_out_ms = None
        player = self._video_player
        if player is not None and hasattr(player, "get_trim_range"):
            trim_in, trim_out = player.get_trim_range()
            if trim_out > trim_in >= 0:
                range_in_ms, range_out_ms = int(trim_in), int(trim_out)
                panel_settings = getattr(self._export_panel, "_current_settings", None)
                if panel_settings is not None and (
                    panel_settings.get("range_in_ms") != range_in_ms
                    or panel_settings.get("range_out_ms") != range_out_ms
                ):
                    panel_settings["range_in_ms"] = range_in_ms
                    panel_settings["range_out_ms"] = range_out_ms
        if range_in_ms is None:
            saved_in = self._project.settings.get("range_in_ms")
            saved_out = self._project.settings.get("range_out_ms")
            try:
                if saved_in is not None and saved_out is not None:
                    if int(saved_out) > int(saved_in) >= 0:
                        range_in_ms, range_out_ms = int(saved_in), int(saved_out)
            except (TypeError, ValueError):
                pass
        if range_in_ms is not None:
            data["range_in_ms"] = range_in_ms
            data["range_out_ms"] = range_out_ms
        return data

    def _on_trim_changed(self, trim_in: int, trim_out: int) -> None:
        """Mark the project dirty when the user sets/clears the trim.

        Also mirrors the range into the export panel settings right away
        (and removes the keys when cleared) so a plain Save persists
        exactly what the monitor shows — no stale range leaks into a
        cleared project. Project restore uses ``set_trim_range``, which
        does not emit, so loading a project never marks it dirty.
        """
        self.mark_dirty()
        panel_settings = (
            getattr(self._export_panel, "_current_settings", None)
            if self._export_panel is not None
            else None
        )
        if panel_settings is None:
            return
        if trim_out > trim_in >= 0:
            panel_settings["range_in_ms"] = int(trim_in)
            panel_settings["range_out_ms"] = int(trim_out)
        else:
            panel_settings.pop("range_in_ms", None)
            panel_settings.pop("range_out_ms", None)

    def _sync_trim_from_settings(self, settings: dict) -> None:
        """Restore the program-monitor export range from saved settings.

        Projects without a valid range reset the trim to (0, 0) so a
        previous project's Set In/Set Out never leaks into this one.
        """
        player = self._video_player
        if player is None or not hasattr(player, "set_trim_range"):
            return
        trim_in = trim_out = 0
        try:
            saved_in = settings.get("range_in_ms")
            saved_out = settings.get("range_out_ms")
            if saved_in is not None and saved_out is not None:
                if int(saved_out) > int(saved_in) >= 0:
                    trim_in, trim_out = int(saved_in), int(saved_out)
        except (TypeError, ValueError):
            pass
        player.set_trim_range(trim_in, trim_out)

    def _update_timecode(self, position_ms: int) -> None:
        """Mirror the timeline playhead in the toolbar timecode display."""
        from src.core.timecode import format_timecode

        self._timecode_label.setText(format_timecode(position_ms))

    def _on_captions_changed(self, cues: list) -> None:
        """Apply Captions-panel edits to the timeline (single undo step)."""
        if self._syncing_subtitles or self._timeline_panel is None:
            return
        self._syncing_subtitles = True
        try:
            self._timeline_panel.set_subtitles(cues, commit=True)
        finally:
            self._syncing_subtitles = False

    def _on_timeline_subtitles_changed(self, cues: list) -> None:
        """Mirror timeline/undo subtitle changes into the Captions panel."""
        if self._syncing_subtitles:
            return
        if self._captions_panel is not None:
            self._syncing_subtitles = True
            try:
                self._captions_panel.set_cues(cues)
            finally:
                self._syncing_subtitles = False
        self.mark_dirty()
        self._refresh_preview_after_edit()

    def _feed_panels_playhead(self, position_ms: int) -> None:
        """Feed playhead to panels that need it for keyframes/captions.

        ``playhead_moved`` is not emitted on the emit=False paths
        (engine position echoes, program-monitor seeks), so those
        callers feed the panels directly.
        """
        if self._properties_panel is not None:
            self._properties_panel.set_playhead_ms(int(position_ms))
        if self._captions_panel is not None:
            self._captions_panel.set_playhead_ms(int(position_ms))

    def _on_engine_position(self, position_ms: int) -> None:
        """Apply a preview-engine position to the timeline, ignoring stale echoes.

        Seeks complete asynchronously. A seek issued earlier (for example
        while the monitor media player is driving playback via the Space
        shortcut) can finish after the playhead has already moved past
        its target; applying that echo would yank the playhead backwards
        (seen on the real EXE when pausing playback). While the engine
        itself is playing, its positions are authoritative and always
        applied. Scrub/edit seeks target the current playhead, so their
        echoes are never behind it.
        """
        if (
            self._preview_engine is not None
            and not self._preview_engine.is_playing
            and self._timeline_panel is not None
            and int(position_ms) < self._timeline_panel.get_playhead()
        ):
            return
        if self._timeline_panel is not None:
            self._timeline_panel.set_playhead(position_ms)
        self._update_timecode(position_ms)
        self._feed_panels_playhead(position_ms)

    def _sync_preview_project(self) -> None:
        """Resync the preview engine fps/resolution with the project.

        Importing a clip sets the project fps to the media fps (e.g. 100);
        without this the engine keeps converting frames at the startup
        fps and playback runs fast with wrong position echoes.
        """
        if self._preview_engine is None:
            return
        fps = float(self._project.settings.get("fps", 30.0) or 30.0)
        resolution = str(self._project.settings.get("resolution", "1920x1080") or "1920x1080")
        self._preview_engine.set_project(fps, resolution)

    def _refresh_preview_after_edit(self, *args) -> None:
        """Drop stale frames and re-render the current timeline position."""
        self.update_timeline_status()
        if self._preview_engine is None or self._timeline_panel is None:
            return
        self._sync_preview_project()
        self._preview_engine.invalidate_cache()
        fps = float(self._project.settings.get("fps", 30.0) or 30.0)
        self._preview_engine.seek(
            frame_from_ms(self._timeline_panel.get_playhead(), fps)
        )

    def _set_preview_mode(self, label: str) -> None:
        """Change Program Monitor preview resolution."""
        mode = {"full": "full", "half": "half", "quarter": "quarter"}.get(
            str(label).strip().lower(), "full"
        )
        if self._preview_engine is not None:
            self._preview_engine.set_mode(mode)

    def _sync_program_preview(self, position_ms: int) -> None:
        """Render the timeline playhead in the Program Monitor."""
        self._feed_panels_playhead(position_ms)
        self._sync_preview_project()
        if self._preview_engine is not None:
            fps = float(self._project.settings.get("fps", 30.0) or 30.0)
            self._preview_engine.seek(frame_from_ms(position_ms, fps))
            return
        player = getattr(self, "_video_player", None)
        if player is not None and hasattr(player, "seek_to"):
            player.seek_to(position_ms)

    def _on_media_selected(self, data: dict) -> None:
        """Load a media-bin clip into the source monitor."""
        path = data.get("path")
        if not path:
            return
        self._monitor_panel.set_source_media(str(path))
        self.status_bar.showMessage(f"Source: {Path(str(path)).name}", 3000)

    # -- Project-panel bins (Step 3): panel intent -> Project mutation -----

    def _on_bin_created(self, name: str) -> None:
        name = str(name or "").strip()
        if not name:
            return
        created = self._project.add_bin(name)
        self._media_bin_panel.set_bins(self._project.bins)
        self.mark_dirty()
        self.status_bar.showMessage(f"Bin created: {created.name}", 3000)

    def _on_bin_rename_requested(self, bin_id: str, name: str) -> None:
        name = str(name or "").strip()
        if not name:
            return
        if self._project.rename_bin(bin_id, name):
            self._media_bin_panel.set_bins(self._project.bins)
            self.mark_dirty()
            self.status_bar.showMessage(f"Bin renamed: {name}", 3000)

    def _on_bin_delete_requested(self, bin_id: str) -> None:
        if self._project.remove_bin(bin_id):
            # Clips fell back to Unsorted inside remove_bin (never deleted).
            self._media_bin_panel.set_bins(self._project.bins)
            self._media_bin_panel.set_clips(self._project.media_clips)
            self.mark_dirty()
            self.status_bar.showMessage("Bin deleted; clips moved to Unsorted", 3000)

    def _on_move_clips_to_bin(self, clip_ids, bin_id) -> None:
        moved = self._project.move_clips(clip_ids, bin_id)
        if not moved:
            return
        self._media_bin_panel.set_clips(self._project.media_clips)
        self.mark_dirty()
        target = "Unsorted"
        if bin_id is not None:
            created = self._project.get_bin(bin_id)
            target = created.name if created is not None else "Unsorted"
        self.status_bar.showMessage(
            f"Moved {moved} clip(s) to {target}", 3000
        )

    def _timeline_ref_paths(self) -> set:
        """Resolved paths currently referenced by timeline items."""
        paths = set()
        for item in self._timeline_panel.snapshot().clips:
            raw = item.get("path")
            if raw:
                try:
                    paths.add(str(Path(raw).resolve()))
                except Exception:
                    paths.add(str(raw))
        return paths

    def _remove_timeline_refs(self, removed_paths: set) -> None:
        """Drop timeline items for *removed_paths* as one undoable step.

        Filters a snapshot copy and restores it (never ``apply_state``,
        which would reset the undo history), then records a single commit.
        """
        panel = self._timeline_panel
        if panel is None:
            return
        before = panel.snapshot()
        state = copy.deepcopy(before)
        kept = []
        for item in before.clips:
            raw = item.get("path")
            try:
                key = str(Path(raw).resolve()) if raw else None
            except Exception:
                key = str(raw) if raw else None
            if key not in removed_paths:
                kept.append(dict(item))
        if len(kept) == len(before.clips):
            return
        state.clips = kept
        panel._restore_state(state)
        panel._commit("Remove clips from project", before)

    def _confirm_remove_clips(self, clips, timeline_ref_count: int) -> str:
        """Ask how to remove *clips* (design D4).

        Returns ``"all"`` (bin + timeline), ``"bin"`` (bin only) or
        ``"cancel"``. Cancel is the default button.
        """
        text = f"Remove {len(clips)} clip(s) from the project bin?"
        if timeline_ref_count:
            text += (
                f"\n{timeline_ref_count} of them are also used on the timeline."
            )
        text += "\nThe files on disk will NOT be deleted."
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Remove from Project")
        box.setText(text)
        cancel_btn = box.addButton(QMessageBox.Cancel)
        if timeline_ref_count:
            all_btn = box.addButton(
                "Remove everywhere", QMessageBox.DestructiveRole
            )
            bin_btn = box.addButton(
                "Remove from bin only", QMessageBox.ActionRole
            )
        else:
            all_btn = box.addButton("Remove", QMessageBox.DestructiveRole)
            bin_btn = None
        box.setDefaultButton(cancel_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is all_btn:
            return "all"
        if bin_btn is not None and clicked is bin_btn:
            return "bin"
        return "cancel"

    def _sync_preview_mode_combo(self, mode) -> None:
        """Mirror the engine's effective preview mode onto the combo."""
        combo = getattr(self, "_preview_mode_combo", None)
        if combo is None:
            return
        text = str(mode or "full").title()
        if combo.currentText() == text:
            return
        combo.blockSignals(True)
        try:
            combo.setCurrentText(text)
        finally:
            combo.blockSignals(False)

    def _append_project_clips(self, clips) -> int:
        """Append project clips sequentially to the V/A timeline targets.

        One undoable batch (``TimelinePanel.append_clips_sequentially``).
        Returns the number of timeline clips added (V+A entries).
        """
        panel = self._timeline_panel
        video_target = panel.video_target()
        audio_target = panel.audio_target()
        entries = []
        for clip in clips or []:
            try:
                dur_ms = int(round(float(clip.duration) * 1000))
            except (TypeError, ValueError):
                continue
            if dur_ms <= 0:
                continue
            if video_target is not None and getattr(clip, "has_video", True):
                entries.append(
                    (
                        {
                            "id": panel._unique_clip_id(f"v_{clip.id}"),
                            "name": clip.name,
                            "path": str(clip.path),
                            "duration": dur_ms,
                            "source_duration_ms": dur_ms,
                            "format": clip.format,
                            "in_point_ms": 0,
                            "out_point_ms": dur_ms,
                            "speed": 1.0,
                        },
                        video_target,
                    )
                )
            if audio_target is not None and getattr(clip, "has_audio", True):
                entries.append(
                    (
                        {
                            "id": panel._unique_clip_id(f"a_{clip.id}"),
                            "name": clip.name,
                            "path": str(clip.path),
                            "duration": dur_ms,
                            "source_duration_ms": dur_ms,
                            "format": clip.format,
                            "in_point_ms": 0,
                            "out_point_ms": dur_ms,
                            "speed": 1.0,
                        },
                        audio_target,
                    )
                )
        if not entries:
            return 0
        return panel.append_clips_sequentially(entries)

    def _on_add_clips_to_timeline_requested(self, clip_ids) -> None:
        """Media Bin 'Add to Timeline': append selection in emitted order."""
        clips = []
        for clip_id in clip_ids or []:
            clip = self._project.get_clip(clip_id) if self._project else None
            if clip is not None:
                clips.append(clip)
        if not clips:
            return
        added = self._append_project_clips(clips)
        if added:
            self.status_bar.showMessage(
                f"Added {added} clip(s) to timeline", 5000
            )

    def _on_source_append_requested(self, path: str) -> None:
        """Source Monitor Append: append the matching project clip."""
        target = str(path or "").replace("\\", "/")
        match = None
        for clip in getattr(self._project, "media_clips", []) or []:
            if str(clip.path).replace("\\", "/") == target:
                match = clip
                break
        if match is None:
            self.status_bar.showMessage(
                "Source clip is not in the project Media Bin", 5000
            )
            return
        added = self._append_project_clips([match])
        if added:
            self.status_bar.showMessage(
                f"Added {added} clip(s) to timeline", 5000
            )

    def _on_source_insert_requested(self, path: str) -> None:
        """Source Monitor Insert: insert the marked range at the playhead.

        Downstream clips on the V/A target tracks shift right by the
        inserted duration in a single undoable step. Without trim
        marks the whole source clip is inserted.
        """
        target = str(path or "").replace("\\", "/")
        match = None
        for clip in getattr(self._project, "media_clips", []) or []:
            if str(clip.path).replace("\\", "/") == target:
                match = clip
                break
        if match is None:
            self.status_bar.showMessage(
                "Source clip is not in the project Media Bin", 5000
            )
            return
        try:
            dur_ms = int(round(float(match.duration) * 1000))
        except (TypeError, ValueError):
            return
        if dur_ms <= 0:
            return
        in_ms, out_ms = self._monitor_panel.in_out_range()
        start_ms = 0 if in_ms is None else max(0, int(in_ms))
        end_ms = dur_ms if out_ms is None else min(dur_ms, int(out_ms))
        if end_ms <= start_ms:
            start_ms, end_ms = 0, dur_ms
        range_ms = end_ms - start_ms
        panel = self._timeline_panel
        entries = []
        for prefix, track in (
            ("v", panel.video_target()),
            ("a", panel.audio_target()),
        ):
            if track is None:
                continue
            if prefix == "v" and not getattr(match, "has_video", True):
                continue
            if prefix == "a" and not getattr(match, "has_audio", True):
                continue
            entries.append(
                (
                    {
                        "id": panel._unique_clip_id(f"{prefix}_{match.id}"),
                        "name": match.name,
                        "path": str(match.path),
                        "duration": range_ms,
                        "source_duration_ms": dur_ms,
                        "format": match.format,
                        "in_point_ms": start_ms,
                        "out_point_ms": end_ms,
                        "speed": 1.0,
                    },
                    track,
                )
            )
        if not entries:
            return
        added = panel.insert_clips_at_playhead(entries, panel.get_playhead())
        if added:
            self.status_bar.showMessage(
                f"Inserted {added} clip(s) at playhead", 5000
            )

    def _on_remove_clips_requested(self, clip_ids) -> None:
        """Remove the given bin clips (design D4), optionally everywhere."""
        clips = []
        seen = set()
        for clip_id in clip_ids or []:
            if clip_id in seen:
                continue
            seen.add(clip_id)
            clip = self._project.get_clip(clip_id) if self._project else None
            if clip is not None:
                clips.append(clip)
        if not clips:
            return
        removed_paths = set()
        for clip in clips:
            raw = getattr(clip, "path", None)
            if raw:
                try:
                    removed_paths.add(str(Path(raw).resolve()))
                except Exception:
                    removed_paths.add(str(raw))
        ref_count = len(removed_paths & self._timeline_ref_paths())
        choice = self._confirm_remove_clips(clips, ref_count)
        if choice == "cancel":
            return
        if choice == "all":
            self._remove_timeline_refs(removed_paths)
        removed = 0
        for clip in clips:
            if self._project.remove_clip(clip.id):
                removed += 1
        if removed:
            self._media_bin_panel.set_clips(self._project.media_clips)
            self.mark_dirty()
        where = "project and timeline" if choice == "all" else "project bin"
        self.status_bar.showMessage(
            f"Removed {removed} clip(s) from {where}", 4000
        )

    def _on_proxy_clips_requested(self, paths) -> None:
        self.generate_proxy(sources=list(paths or []))

    def _on_rename_clip_requested(self, clip_id: str, display_name: str) -> None:
        clip = self._project.get_clip(clip_id)
        if clip is None:
            return
        clip.display_name = display_name.strip()
        self._media_bin_panel.set_clips(self._project.media_clips)
        self.mark_dirty()
        self.status_bar.showMessage(f"Renamed clip: {clip.label}", 3000)

    def _on_reveal_clip_requested(self, path: str) -> None:
        target = Path(path)
        try:
            if target.is_file():
                subprocess.Popen(["explorer", f"/select,{target}"], creationflags=no_window_creationflags())
            elif target.parent.is_dir():
                subprocess.Popen(["explorer", str(target.parent)], creationflags=no_window_creationflags())
                self.status_bar.showMessage(
                    "File not found — opened containing folder", 4000
                )
            else:
                self.status_bar.showMessage(f"File not found: {target}", 4000)
        except Exception:
            logger.exception("Reveal in Explorer failed")
            self.status_bar.showMessage(f"File not found: {target}", 4000)

    def _focus_panel(self, target: str) -> None:
        """Raise the dock that owns the requested effect control."""
        docks = {
            "text": self._export_dock,
            "chroma": self._export_dock,
            "export": self._export_dock,
            "color": self._color_dock,
            "properties": self._properties_dock,
            "captions": self._captions_dock,
            "subtitles": self._captions_dock,
        }
        dock = docks.get(target)
        if dock is not None:
            dock.show()
            dock.raise_()
            dock.widget().setFocus()

    def _apply_grade(self, grade: dict) -> None:
        """Push Color-panel values into the export grade settings."""
        if self._export_panel is None:
            return
        settings = self._export_panel.current_settings()
        settings["grade"] = grade
        self._export_panel.set_export_settings(settings)
        self._refresh_preview_after_edit()

    def _apply_lut_path(self, path: str) -> None:
        """Push the Color-panel LUT choice into the export settings."""
        if self._export_panel is None:
            return
        settings = self._export_panel.current_settings()
        settings["lut_path"] = path or None
        self._export_panel.set_export_settings(settings)
        self._refresh_preview_after_edit()

    def _apply_clip_properties(self, values: dict) -> None:
        """Apply Properties-panel edits to the selected timeline clip."""
        if self._timeline_panel is None:
            return
        clip_id = values.pop("id", None)
        if not clip_id or not self._timeline_panel.update_clip(clip_id, values):
            self.status_bar.showMessage("No editable clip selected", 3000)
            return
        self.status_bar.showMessage("Clip properties updated", 3000)

    # ------------------------------------------------------------------
    # Proxy editing
    # ------------------------------------------------------------------

    def _enable_proxy_for_auto(self) -> None:
        try:
            settings = dict(self._proxy_manager.settings.to_dict())
        except Exception:
            settings = {}
        settings.update(enabled=True, folder=str(default_proxy_dir()))
        try:
            self._proxy_manager.set_settings(settings)
        except Exception:
            return
        action = getattr(self, "_use_proxies_action", None)
        if action is not None:
            try:
                action.blockSignals(True)
                action.setChecked(True)
            except Exception:
                pass
            finally:
                try:
                    action.blockSignals(False)
                except Exception:
                    pass
        if self._export_panel is not None:
            try:
                self._export_panel.set_export_settings(
                    {"proxy": self._proxy_manager.settings.to_dict()}
                )
            except Exception:
                pass

    def _queue_auto_proxy(self, clip) -> bool:
        """Queue a background H.264 proxy for heavy/incompatible clips.

        Never blocks and never raises: returns False when no proxy is
        needed/already pending/available. The original file is only
        read; the proxy is written under the LocalAppData cache dir.
        """
        try:
            source = str(getattr(clip, "path", "") or "")
            if not source:
                return False
            info = _clip_info(clip)
            if not needs_proxy(info):
                return False
            folder = default_proxy_dir()
            dest = proxy_path_for(source, folder)
            if dest.is_file():
                self._enable_proxy_for_auto()
                return True
            pending = getattr(self, "_pending_proxies", None)
            if pending is None:
                pending = set()
                self._pending_proxies = pending
            if source in pending:
                return False
            pool = getattr(self, "_proxy_pool", None)
            signals = getattr(self, "_proxy_signals", None)
            if pool is None or signals is None:
                return False
            pending.add(source)
            try:
                ffmpeg_bin = self._ffmpeg_manager.resolve("ffmpeg") or "ffmpeg"
            except Exception:
                ffmpeg_bin = getattr(self._proxy_manager, "ffmpeg_bin", "ffmpeg") or "ffmpeg"
            worker = _AutoProxyWorker(
                source,
                info,
                signals,
                ffmpeg_bin=ffmpeg_bin,
                folder=folder,
                resolution=choose_proxy_resolution(info),
            )
            self.status_bar.showMessage(
                f"Generating proxy for {Path(source).name}\u2026"
            )
            pool.start(worker)
            return True
        except Exception:
            return False

    def _on_auto_proxy_progress(self, source: str, message: str) -> None:
        pending = getattr(self, "_pending_proxies", set())
        if str(source) in pending:
            try:
                self.status_bar.showMessage(str(message))
            except Exception:
                pass

    def _on_auto_proxy_finished(self, source, proxy, ok, message) -> None:
        pending = getattr(self, "_pending_proxies", None)
        if pending is not None:
            pending.discard(str(source))
        if ok and proxy and Path(str(proxy)).is_file():
            self._enable_proxy_for_auto()
            try:
                self.status_bar.showMessage(
                    "Proxy ready \u2014 using proxy media for preview "
                    "(export uses original)",
                    5000,
                )
            except Exception:
                pass
            # Reload previews that are showing this source onto the proxy.
            try:
                monitor = self._monitor_panel
                if monitor is not None and str(
                    getattr(monitor, "_source_path", "") or ""
                ) == str(source):
                    monitor.set_source_media(str(source), preview_path=str(proxy))
            except Exception:
                pass
            try:
                player = self._video_player
                current = getattr(player, "_media_path", None) if player else None
                if current is not None and str(current) == str(source):
                    player.load_media(Path(str(source)), preview_path=Path(str(proxy)))
            except Exception:
                pass
            try:
                self._refresh_preview_after_edit()
            except Exception:
                pass
        else:
            try:
                self.status_bar.showMessage(
                    f"Proxy failed for {Path(str(source)).name}: {message}", 8000
                )
            except Exception:
                pass

    def toggle_proxies(self, enabled: bool) -> None:
        """Enable/disable proxy playback using the export-panel settings."""
        settings = (
            self._export_panel.proxy_settings()
            if self._export_panel is not None
            else {}
        )
        settings["enabled"] = bool(enabled)
        _prev_folder = getattr(getattr(self._proxy_manager, "settings", None), "folder", "")
        if _prev_folder and Path(str(_prev_folder)).is_absolute():
            settings["folder"] = str(_prev_folder)
        self._proxy_manager.set_settings(settings)
        if self._export_panel is not None:
            current = self._export_panel.current_settings()
            current["proxy"] = self._proxy_manager.settings.to_dict()
            self._export_panel.set_export_settings(current)
        self.status_bar.showMessage(
            "Proxy media enabled" if enabled else "Proxy media disabled", 3000
        )

    def generate_proxy(
        self, source: Optional[str] = None, sources=None
    ) -> bool:
        """Generate proxies, with error handling.

        With an explicit *source* only that file is proxied (the Export
        panel's Generate Proxy button, which is scoped to its input).
        With *sources* (a list, the Media Bin bulk action) only those
        files are proxied, skipping ones missing on disk.
        Without either (toolbar / File menu / Ctrl+P) proxies are generated
        for **all imported media clips**, reusing existing proxy files.
        """
        explicit = bool(source)
        skipped_offline = 0
        if sources:
            wanted = list(dict.fromkeys(str(p) for p in sources if p))
            on_disk = [p for p in wanted if Path(p).is_file()]
            skipped_offline = len(wanted) - len(on_disk)
            sources = on_disk
            if not sources:
                QMessageBox.warning(
                    self, "Proxy Error", "No selected clip exists on disk."
                )
                return False
        elif not source:
            sources = list(
                dict.fromkeys(
                    str(clip.path)
                    for clip in self._project.media_clips
                    if getattr(clip, "path", None)
                )
            )
            if not sources:
                current = getattr(self._video_player, "_media_path", None)
                sources = [str(current)] if current else []
            if not sources:
                QMessageBox.warning(self, "Proxy Error", "No media file loaded.")
                return False
        else:
            sources = [str(source)]
        try:
            _proxy_settings = (
                self._export_panel.proxy_settings()
                if self._export_panel is not None
                else None
            )
            _prev_folder = getattr(
                getattr(self._proxy_manager, "settings", None), "folder", ""
            )
            if _proxy_settings and _prev_folder and Path(str(_prev_folder)).is_absolute():
                _proxy_settings = dict(_proxy_settings)
                _proxy_settings["folder"] = str(_prev_folder)
            self._proxy_manager.set_settings(_proxy_settings)
            self._proxy_manager.ffmpeg_bin = (
                self._ffmpeg_manager.resolve("ffmpeg") or "ffmpeg"
            )
            error = self._ffmpeg_manager.validate()
            if error:
                QMessageBox.critical(self, "Proxy Error", error)
                return False
            if explicit or len(sources) == 1:
                ok, message = self._proxy_manager.ensure(sources[0])
                if not ok:
                    logger.error("Proxy generation failed: %s", message)
                    QMessageBox.critical(self, "Proxy Error", message)
                    self.status_bar.showMessage(message, 5000)
                    return False
                self.status_bar.showMessage(f"Proxy ready: {message}", 5000)
                return True
            existing = sum(
                1
                for item in sources
                if self._proxy_manager.path_for(item).is_file()
            )
            ready, failures = self._proxy_manager.ensure_all(sources)
        except Exception:
            logger.exception("Proxy generation failed")
            QMessageBox.critical(self, "Proxy Error", "Unexpected proxy error.")
            return False
        if failures and not ready:
            message = failures[0][1]
            logger.error("Proxy generation failed: %s", message)
            QMessageBox.critical(self, "Proxy Error", message)
            self.status_bar.showMessage(message, 5000)
            return False
        message = (
            f"Proxies ready: {len(ready)}/{len(sources)} "
            f"({existing} already existed)"
        )
        if skipped_offline:
            message += f"; {skipped_offline} offline skipped"
        self.status_bar.showMessage(message, 8000)
        if failures:
            logger.error("Some proxies failed: %s", failures)
            QMessageBox.warning(
                self,
                "Proxy Error",
                f"{len(failures)} proxy generation(s) failed. "
                f"First error: {failures[0][1]}",
            )
        return True

    # ------------------------------------------------------------------
    # Undo / Redo
    # ------------------------------------------------------------------

    def _on_history_changed(self, can_undo: bool, can_redo: bool) -> None:
        """Keep buttons, shortcuts and status in sync with the history stack."""
        self.undo_btn.setEnabled(bool(can_undo))
        self.redo_btn.setEnabled(bool(can_redo))
        self._undo_action.setEnabled(bool(can_undo))
        self._redo_action.setEnabled(bool(can_redo))
        self._redo_alt_action.setEnabled(bool(can_redo))

    def undo(self) -> None:
        """Undo the latest timeline edit with guarded error handling."""
        if self._timeline_panel is None:
            return
        try:
            if self._timeline_panel.undo():
                self.status_bar.showMessage("Undo", 2000)
        except Exception:
            logger.exception("Undo failed")
            self.status_bar.showMessage("Undo failed (see log)", 5000)

    def redo(self) -> None:
        """Redo the latest undone timeline edit with guarded error handling."""
        if self._timeline_panel is None:
            return
        try:
            if self._timeline_panel.redo():
                self.status_bar.showMessage("Redo", 2000)
        except Exception:
            logger.exception("Redo failed")
            self.status_bar.showMessage("Redo failed (see log)", 5000)

    # ------------------------------------------------------------------
    # Keyboard shortcuts
    # ------------------------------------------------------------------

    def _install_shortcuts(self) -> None:
        """Register NLE key handlers and an application-wide event filter."""
        self._shortcut_handlers = {
            "play_pause": self._shortcut_play_pause,
            "previous_frame": self._shortcut_previous_frame,
            "next_frame": self._shortcut_next_frame,
            "set_in": self._shortcut_set_in,
            "set_out": self._shortcut_set_out,
            "clear_trim": self._shortcut_clear_trim,
            "split": self._shortcut_split,
            "roll_edit": self._shortcut_roll_edit,
            "slip_edit": self._shortcut_slip_edit,
            "slide_edit": self._shortcut_slide_edit,
            "duplicate": self._shortcut_duplicate,
            "delete": self._shortcut_delete,
            "ripple_delete": self._shortcut_ripple_delete,
            "select_tool": self._shortcut_select_tool,
            "razor_tool": self._shortcut_razor_tool,
            "zoom_in": self._shortcut_zoom_in,
            "zoom_out": self._shortcut_zoom_out,
            "zoom_fit": self._shortcut_zoom_fit,
            "go_start": self._shortcut_go_start,
            "go_end": self._shortcut_go_end,
            "select_all": self._shortcut_select_all,
            "undo": self._shortcut_undo,
            "redo": self._shortcut_redo,
            "copy": self._shortcut_copy,
            "paste": self._shortcut_paste,
            "add_marker": self._shortcut_add_marker,
            "next_marker": self._shortcut_next_marker,
            "previous_marker": self._shortcut_previous_marker,
            "toggle_snap": self._shortcut_toggle_snap,
            "toggle_track_visibility": self._shortcut_toggle_visibility,
            "shuttle_reverse": self._shortcut_shuttle_reverse,
            "shuttle_pause": self._shortcut_shuttle_pause,
            "shuttle_forward": self._shortcut_shuttle_forward,
        }
        application = QApplication.instance()
        if application is not None:
            application.installEventFilter(self)

    @staticmethod
    def _class_name_of(widget: Any) -> str:
        """Return the Qt meta class name of *widget* (or its type name)."""
        if hasattr(widget, "metaObject"):
            return widget.metaObject().className()
        return type(widget).__name__

    def _event_targets_text_input(self, obj: Any) -> bool:
        """Return whether a key event is aimed at a text-entry widget.

        Real Windows key input reaches QApplication-level filters with the
        top-level QWindow as ``obj`` while ``QApplication.focusWidget()``
        is the spinbox/line edit that will actually receive the keys
        (QA-verified: obj='QWidgetWindow', focus='QDoubleSpinBox'), so
        checking ``obj`` alone let bound shortcuts (Ctrl+A, S, Space,
        arrows) fire while typing into fields. The focus widget is
        authoritative; walk it and the event target up their parent
        chains so spinbox line edits (focus reports the spinbox, or the
        line edit finds the spinbox as an ancestor) are covered too.
        """
        candidates: List[Any] = []
        focus = QApplication.focusWidget()
        if focus is not None:
            candidates.append(focus)
        if obj is not None and obj is not focus:
            candidates.append(obj)
        for candidate in candidates:
            current = candidate
            while current is not None:
                if is_text_input_class(self._class_name_of(current)):
                    return True
                current = current.parent() if hasattr(current, "parent") else None
        return False

    @staticmethod
    def _modifier_bits(event) -> int:
        """Return *event*'s keyboard modifiers as a plain int bitmask.

        PySide6 6.12 returns a plain ``KeyboardModifier`` enum from
        ``event.modifiers()``: ``int()`` on it raises ``TypeError``
        (seen on app close / shortcut dispatch), while ``.value`` is
        the Qt modifier bitmask the shortcut resolver expects.
        """
        modifiers = event.modifiers()
        value = getattr(modifiers, "value", None)
        if isinstance(value, int):
            return value
        return int(modifiers)

    def eventFilter(self, obj, event) -> bool:
        """Dispatch NLE shortcuts, ignoring keys typed into text widgets."""
        if event.type() == QEvent.KeyPress and self.isActiveWindow():
            if not self._event_targets_text_input(obj):
                modifiers = self._modifier_bits(event)
                sequence = QKeySequence(modifiers | event.key()).toString()
                action = resolve_shortcut(sequence, context="nle")
                if action is not None:
                    self._dispatch_binding(action)
                    return True
        return super().eventFilter(obj, event)

    def _dispatch_binding(self, action: ShortcutAction) -> None:
        """Run a resolved shortcut with guarded error handling."""
        try:
            dispatch_shortcut(action, self._shortcut_handlers)
        except Exception:
            logger.exception("Shortcut %s failed", action.action_id)
            self.status_bar.showMessage("Shortcut failed (see log)", 5000)

    def _shortcut_play_pause(self) -> None:
        # A5: Space used to toggle only the Source Monitor's QMediaPlayer.
        # Its positionChanged advanced the timeline playhead through
        # set_playhead(emit=False), so no preview seek was ever issued
        # and the Program Monitor picture froze while the timecode
        # ran. The Play button works because it routes to the
        # PreviewEngine while the preview surface is active. Route
        # Space down that same path (one clock) whenever the engine
        # is playing or owns the surface; a playing source monitor
        # keeps its own toggle, and with no timeline preview active
        # Space still plays the source monitor as before.
        engine = self._preview_engine
        if engine is not None and engine.is_playing:
            engine.pause()
            return
        if self._monitor_panel is not None and self._monitor_panel.is_playing():
            self._monitor_panel.play_pause()
            return
        player = self._video_player
        if player is not None and player.is_preview_active():
            if self._monitor_panel is not None:
                self._monitor_panel.pause_all()
            player.toggle_play()
            return
        if self._monitor_panel is not None:
            self._monitor_panel.play_pause()

    def _shortcut_previous_frame(self) -> None:
        if self._monitor_panel is not None:
            self._monitor_panel.previous_frame()

    def _shortcut_next_frame(self) -> None:
        if self._monitor_panel is not None:
            self._monitor_panel.next_frame()

    def _shortcut_set_in(self) -> None:
        if self._monitor_panel is not None:
            self._monitor_panel.set_in()

    def _shortcut_set_out(self) -> None:
        if self._monitor_panel is not None:
            self._monitor_panel.set_out()

    def _shortcut_clear_trim(self) -> None:
        if self._monitor_panel is not None:
            self._monitor_panel.clear_trim()
        if self._timeline_panel is not None:
            self._timeline_panel.set_in_out_range(None, None)

    # Phase 3 (Step 3.2): J/K/L shuttle on the active surface. The
    # Program player owns the clock while its preview surface is active;
    # otherwise the Source Monitor panel is the active surface.
    def _shuttle_target(self):
        player = self._video_player
        if player is not None and player.is_preview_active():
            return player
        return self._monitor_panel

    def _shortcut_shuttle_forward(self) -> None:
        target = self._shuttle_target()
        if target is None:
            return
        if target is not self._video_player and self._video_player is not None:
            self._video_player.shuttle_pause()
        rate = target.shuttle_step(1)
        self.status_bar.showMessage(f"Shuttle {rate:g}x", 2000)

    def _shortcut_shuttle_reverse(self) -> None:
        target = self._shuttle_target()
        if target is None:
            return
        if target is not self._video_player and self._video_player is not None:
            self._video_player.shuttle_pause()
        rate = target.shuttle_step(-1)
        self.status_bar.showMessage(f"Shuttle {rate:g}x", 2000)

    def _shortcut_shuttle_pause(self) -> None:
        # K stops shuttle on both surfaces (and pauses playback).
        if self._video_player is not None:
            self._video_player.shuttle_pause()
        if self._monitor_panel is not None:
            self._monitor_panel.shuttle_pause()
        self.status_bar.showMessage("Shuttle stopped", 2000)

    def _shortcut_split(self) -> None:
        if self._timeline_panel is not None and not self._timeline_panel.split_at_playhead():
            self.status_bar.showMessage("No editable clip at playhead", 3000)

    def _shortcut_roll_edit(self) -> None:
        if self._timeline_panel is not None and not self._timeline_panel.roll_selected(1):
            self.status_bar.showMessage("No adjacent clip to roll", 2000)

    def _shortcut_slip_edit(self) -> None:
        if self._timeline_panel is not None and not self._timeline_panel.slip_selected(1):
            self.status_bar.showMessage("Select one clip to slip", 2000)

    def _shortcut_slide_edit(self) -> None:
        if self._timeline_panel is not None and not self._timeline_panel.slide_selected(1):
            self.status_bar.showMessage("Select one clip to slide", 2000)

    def _shortcut_duplicate(self) -> None:
        if self._timeline_panel is not None and not self._timeline_panel.duplicate_selected():
            self.status_bar.showMessage("No editable clip selected", 2000)

    def _confirm_delete(self, ripple: bool = False) -> bool:
        if self._timeline_panel is None:
            return False
        count = len(self._timeline_panel.selected_clip_ids())
        if count <= 1:
            return True
        action = "ripple delete" if ripple else "delete"
        answer = QMessageBox.question(
            self,
            "Confirm Delete",
            f"{action.title()} {count} selected clips?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        return answer == QMessageBox.Yes

    def _shortcut_delete(self) -> None:
        if self._timeline_panel is None:
            return
        if not self._confirm_delete():
            return
        if not self._timeline_panel.delete_selected():
            self.status_bar.showMessage("No editable clip selected", 3000)

    def _shortcut_ripple_delete(self) -> None:
        if self._timeline_panel is None:
            return
        if not self._confirm_delete(ripple=True):
            return
        if not self._timeline_panel.delete_selected(ripple=True):
            self.status_bar.showMessage("No editable clip selected", 3000)

    def _shortcut_select_tool(self) -> None:
        if self._timeline_panel is not None:
            self._timeline_panel.set_tool("select")

    def _shortcut_razor_tool(self) -> None:
        if self._timeline_panel is not None:
            self._timeline_panel.set_tool("razor")

    def _shortcut_zoom_in(self) -> None:
        if self._timeline_panel is not None:
            self._timeline_panel.zoom_at(1.25)

    def _shortcut_zoom_out(self) -> None:
        if self._timeline_panel is not None:
            self._timeline_panel.zoom_at(1 / 1.25)

    def _shortcut_zoom_fit(self) -> None:
        if self._timeline_panel is not None:
            self._timeline_panel.zoom_fit()

    def _shortcut_go_start(self) -> None:
        if self._timeline_panel is not None:
            self._timeline_panel.set_playhead(0, emit=True)

    def _shortcut_go_end(self) -> None:
        if self._timeline_panel is None:
            return
        end = max(
            [
                0,
                *(
                    int(item.get("start", 0)) + int(item.get("duration", 0))
                    for item in self._timeline_panel.snapshot().clips
                ),
            ]
        )
        self._timeline_panel.set_playhead(end, emit=True)

    def _shortcut_select_all(self) -> None:
        if self._timeline_panel is not None:
            self._timeline_panel.select_all()

    def _shortcut_undo(self) -> None:
        if self._timeline_panel is not None and not self._timeline_panel.undo():
            self.status_bar.showMessage("Nothing to undo", 2000)

    def _shortcut_redo(self) -> None:
        if self._timeline_panel is not None and not self._timeline_panel.redo():
            self.status_bar.showMessage("Nothing to redo", 2000)

    def _shortcut_copy(self) -> None:
        if self._timeline_panel is None:
            return
        count = self._timeline_panel.copy_selected()
        self.status_bar.showMessage(f"Copied {count} clip(s)", 2000)

    def _shortcut_paste(self) -> None:
        if self._timeline_panel is not None and not self._timeline_panel.paste_clips():
            self.status_bar.showMessage("Clipboard is empty", 2000)

    def _shortcut_add_marker(self) -> None:
        if self._timeline_panel is not None and not self._timeline_panel.add_marker():
            self.status_bar.showMessage("Marker already exists at playhead", 2000)

    def _shortcut_next_marker(self) -> None:
        if self._timeline_panel is None:
            return
        if self._timeline_panel.next_marker() is None:
            self.status_bar.showMessage("No next marker", 2000)

    def _shortcut_previous_marker(self) -> None:
        if self._timeline_panel is None:
            return
        if self._timeline_panel.previous_marker() is None:
            self.status_bar.showMessage("No previous marker", 2000)

    def _shortcut_toggle_snap(self) -> None:
        if self._timeline_panel is not None:
            enabled = not self._timeline_panel.is_snap_enabled()
            self._timeline_panel.set_snap_enabled(enabled)
            self.status_bar.showMessage(
                f"Snapping {'enabled' if enabled else 'disabled'}", 2000
            )

    def _shortcut_toggle_visibility(self) -> None:
        if self._timeline_panel is None:
            return
        playhead = self._timeline_panel.get_playhead()
        track = self._timeline_panel._clip_id_at_playhead()
        if track is None:
            self.status_bar.showMessage("No clip at playhead", 3000)
            return
        item = self._timeline_panel._find_item(track)
        if item is None:
            return
        index = int(item.clip_data.get("track_index", 0))
        self._timeline_panel.set_track_visibility(
            index, not self._timeline_panel.is_track_hidden(index)
        )

    # ------------------------------------------------------------------
    # Project save / load
    # ------------------------------------------------------------------

    def current_project_path(self) -> Optional[Path]:
        """Return the path of the currently open project, if any."""
        return self._session.project_path

    def _build_document(self) -> ProjectDocument:
        settings = (
            self._export_panel.current_settings() if self._export_panel else {}
        )
        # The live Set In/Set Out trim only reaches the panel settings
        # when the export provider runs; overlay it here so a plain
        # Set In/Set Out -> Save persists the range for reopen.
        player = self._video_player
        if player is not None and hasattr(player, "get_trim_range"):
            trim_in, trim_out = player.get_trim_range()
            if trim_out > trim_in >= 0:
                settings["range_in_ms"] = int(trim_in)
                settings["range_out_ms"] = int(trim_out)
        return ProjectDocument(
            name=self._project.name,
            timeline=(
                self._timeline_panel.snapshot()
                if self._timeline_panel
                else TimelineState()
            ),
            playhead_ms=(
                self._timeline_panel.get_playhead() if self._timeline_panel else 0
            ),
            export_settings=settings,
            text_style=settings.get("text_style"),
            view={
                **(
                    self._timeline_panel.view_state()
                    if self._timeline_panel
                    else {}
                ),
                "workspace": self.workspace_state(),
                # Project-panel view state (Step 2): mode/sort/icon size/bin.
                "media_bin": (
                    self._media_bin_panel.view_state()
                    if self._media_bin_panel
                    else {}
                ),
            },
            # Project-panel state: bins + every bin clip in saved order
            # (including clips never placed on the timeline and clips whose
            # files are currently missing). Clip array order is the saved
            # order; paths are stored posix like timeline clip paths.
            media_bin={
                "version": 1,
                "bins": [
                    {"id": b.id, "name": b.name}
                    for b in getattr(self._project, "bins", [])
                ],
                "clips": [
                    {**clip.to_dict(), "path": Path(clip.path).as_posix()}
                    for clip in self._project.media_clips
                ],
            },
            created_at=self._project.created_at.isoformat(),
            modified_at=datetime.now().isoformat(),
        )

    def save_project(self) -> bool:
        """Save to the current project path, or prompt with Save As."""
        path = self._session.project_path
        if path is None:
            return self.save_as_project()
        return self._write_project(path)

    def save_as_project(self) -> bool:
        """Prompt for a ``.tvs`` path and save the project there."""
        # Default to the per-user projects folder, never the CWD: when the
        # frozen EXE runs from C:\Program Files the CWD may be read-only.
        projects_dir = user_projects_dir()
        try:
            projects_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            projects_dir = Path.home()
        default = projects_dir / f"{self._project.name.replace(' ', '_')}{PROJECT_EXTENSION}"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Project",
            str(self._session.project_path or default),
            f"Talib Video Studio Project (*{PROJECT_EXTENSION})",
        )
        if not path:
            return False
        return self._write_project(Path(path), update_path=True)

    def _write_project(self, path: Path, update_path: bool = False) -> bool:
        try:
            success, message = write_project(path, self._build_document())
        except Exception:
            logger.exception("Save project failed")
            QMessageBox.critical(self, "Save Failed", "Unexpected error while saving.")
            return False
        if not success:
            logger.error("Save project failed: %s", message)
            QMessageBox.critical(self, "Save Failed", message)
            self.status_bar.showMessage(message, 5000)
            return False

        target = Path(message)
        self._project.modified_at = datetime.now()
        if update_path or self._session.project_path is None:
            self._session.project_path = target
            self._project.name = target.stem
        self._session.add_recent_project(target)
        self._session.last_opened = datetime.now()
        self.clear_dirty()
        self.status_bar.showMessage(f"Saved {target.name}", 3000)
        return True

    def open_project(self) -> bool:
        """Prompt for a ``.tvs`` project and restore its full state."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Project",
            str(self._session.project_path or Path.home()),
            f"Talib Video Studio Project (*{PROJECT_EXTENSION})",
        )
        if not path:
            return False
        try:
            document, message = load_project(Path(path))
        except Exception:
            logger.exception("Open project failed")
            QMessageBox.critical(self, "Open Failed", "Unexpected error while opening.")
            return False
        if document is None:
            logger.error("Open project failed: %s", message)
            QMessageBox.critical(self, "Open Failed", message)
            self.status_bar.showMessage(message, 5000)
            return False
        try:
            self._restore_document(document, Path(path))
        except Exception:
            logger.exception("Restoring project failed")
            QMessageBox.critical(self, "Open Failed", "Could not restore project state.")
            return False
        self.clear_dirty()
        self.update_timeline_status()

        self.status_bar.showMessage(message, 5000)
        if "missing" in message:
            QMessageBox.warning(self, "Missing Source Media", message)
        return True

    def _restore_document(self, document: ProjectDocument, path: Path) -> None:
        self._project.name = document.name
        self._project.created_at = (
            datetime.fromisoformat(document.created_at)
            if document.created_at
            else datetime.now()
        )
        self._project.modified_at = (
            datetime.fromisoformat(document.modified_at)
            if document.modified_at
            else datetime.now()
        )
        if self._timeline_panel is not None:
            fps = float(document.export_settings.get("fps", 30) or 30)
            self._project.settings["fps"] = fps
            self._timeline_panel.set_fps(fps)
            self._sync_preview_project()
            self._timeline_panel.apply_state(
                document.timeline, document.playhead_ms, reset_history=True
            )
            self._timeline_panel.apply_view_state(document.view)
        if "workspace" in document.view:
            self.apply_workspace_state(document.view["workspace"])
        from src.app.project import Bin, MediaClip

        media_bin = document.media_bin
        if not isinstance(media_bin, dict):
            media_bin = {}
        saved_clips = media_bin.get("clips")
        if isinstance(saved_clips, list):
            # Persisted Project-panel state (Step 1): restore bins and clips
            # exactly as saved, in saved order — including bin-only clips
            # and clips whose files are currently missing (kept, not
            # dropped; the offline badge itself arrives in Step 5).
            restored_bins: List[Bin] = []
            bin_ids = set()
            for raw in media_bin.get("bins") or []:
                if not isinstance(raw, dict):
                    continue
                bin_id = str(raw.get("id", ""))
                if not bin_id or bin_id in bin_ids:
                    continue
                bin_ids.add(bin_id)
                restored_bins.append(
                    Bin(id=bin_id, name=str(raw.get("name", "")))
                )
            restored: List[MediaClip] = []
            seen_ids = set()
            for data in saved_clips:
                if not isinstance(data, dict):
                    continue
                clip_path = str(data.get("path", ""))
                clip_id = str(data.get("id", ""))
                if not clip_path or not clip_id or clip_id in seen_ids:
                    continue
                seen_ids.add(clip_id)
                try:
                    size = int(data.get("size", 0) or 0)
                except (TypeError, ValueError):
                    size = 0
                try:
                    duration = float(data.get("duration", 0) or 0)
                except (TypeError, ValueError):
                    duration = 0.0
                try:
                    imported_at = datetime.fromisoformat(
                        str(data.get("imported_at", ""))
                    )
                except ValueError:
                    imported_at = datetime.now()
                bin_id = data.get("bin_id")
                restored.append(
                    MediaClip(
                        id=clip_id,
                        name=str(data.get("name") or Path(clip_path).name),
                        path=Path(clip_path),
                        duration=duration,
                        resolution=str(data.get("resolution", "1920x1080")),
                        fps=float(data.get("fps", 30.0) or 30.0),
                        format=str(
                            data.get(
                                "format", Path(clip_path).suffix.lstrip(".")
                            )
                        ),
                        size=size,
                        imported_at=imported_at,
                        display_name=str(data.get("display_name", "") or ""),
                        bin_id=(
                            str(bin_id)
                            if bin_id is not None and str(bin_id) in bin_ids
                            else None
                        ),
                    )
                )
            self._project.bins = restored_bins
        else:
            # Legacy .tvs (no media_bin section): reconstruct bin clips from
            # timeline clips exactly as before this feature existed.
            self._project.bins = []
            restored = []
            seen_paths = set()
            for data in document.timeline.clips:
                clip_path = str(data.get("path", ""))
                if (
                    not clip_path
                    or clip_path in seen_paths
                    or not Path(clip_path).is_file()
                ):
                    continue
                seen_paths.add(clip_path)
                try:
                    size = Path(clip_path).stat().st_size
                except OSError:
                    size = 0
                restored.append(
                    MediaClip(
                        id=str(data.get("id", f"m{len(restored)}")),
                        name=Path(clip_path).name,
                        path=Path(clip_path),
                        duration=float(data.get("duration", 0)) / 1000.0,
                        resolution=str(data.get("resolution", "1920x1080")),
                        fps=float(data.get("fps", 30.0) or 30.0),
                        format=str(
                            data.get("format", Path(clip_path).suffix.lstrip("."))
                        ),
                        size=size,
                        imported_at=datetime.now(),
                    )
                )
        self._project.media_clips = restored
        self._media_bin_panel.set_clips(restored)
        # Step 3: give the panel its bins before applying the saved view
        # state (which may name a real bin in selected_bin_id).
        self._media_bin_panel.set_bins(self._project.bins)
        # Apply the saved Project-panel view state (Step 2) if present.
        mb_view = document.view.get("media_bin") if isinstance(document.view, dict) else None
        if isinstance(mb_view, dict):
            self._media_bin_panel.apply_view_state(mb_view)
        # Proxy settings always end up in panel + manager + toolbar action
        # together. Old projects without a "proxy" key (or with partial
        # sub-keys) get normalize_proxy's defaults instead of leaking the
        # previous project's values in this session.
        proxy = normalize_proxy(document.export_settings.get("proxy"))
        if self._export_panel is not None:
            settings = dict(document.export_settings)
            settings["proxy"] = proxy.to_dict()
            # Old projects may omit "codec" entirely (saved Auto now
            # stores "auto"; both map to the Auto combo entry) and omit
            # "lut_path"; normalize both so loading such a project
            # resets the combo and clears the export LUT instead of
            # leaking the previous project's values in this session.
            settings.setdefault("codec", None)
            settings.setdefault("lut_path", None)
            if document.text_style is not None:
                settings["text_style"] = document.text_style
            self._export_panel.set_export_settings(settings)
            # The Color panel only syncs the LUT once at startup; mirror
            # the loaded project's LUT into it (no signal emission).
            if self._color_panel is not None:
                self._color_panel.set_lut_path(settings.get("lut_path"))
        self._proxy_manager.set_settings(proxy.to_dict())
        self._use_proxies_action.setChecked(proxy.enabled)
        # Restore the saved Set In/Set Out export range into the
        # program monitor (reset when the project has none).
        self._sync_trim_from_settings(document.export_settings)

        self._session.project_path = path
        self._session.add_recent_project(path)
        self._session.last_opened = datetime.now()
        self.setWindowTitle(f"{self._title_name()} — Talib Video Studio")

        first_path = next(
            (str(clip.get("path")) for clip in document.timeline.clips if clip.get("path")),
            None,
        )
        if first_path and Path(first_path).is_file():
            self._video_player.load_media(Path(first_path))
            if self._monitor_panel is not None:
                self._monitor_panel.set_source_media(first_path)
            self.file_status.setText(f"File: {Path(first_path).name}")
            self.export_btn.setEnabled(True)
        else:
            self.file_status.setText("No media loaded")
            self.export_btn.setEnabled(False)
        self._sync_program_preview(document.playhead_ms)

    # ------------------------------------------------------------------
    # Public API for Parts 2–4
    # ------------------------------------------------------------------

    def handle_import(self) -> None:
        """Open ImportMediaDialog and, on acceptance, load the chosen file.

        Enables the Export Video button and updates the status bar.
        """
        path = show_import_dialog(self)
        if path is None:
            return
        self._start_import_single(path)

    # -- non-blocking import (ffprobe runs on a pool worker) ----------
    def _set_import_busy(self, busy: bool) -> None:
        self._import_pending = bool(busy)
        btn = getattr(self, "import_btn", None)
        if btn is not None:
            btn.setEnabled(not busy)

    def _start_import_single(self, path) -> None:
        """Probe *path* in the background, then finish on the GUI thread."""
        path = Path(path)
        if self._import_pending:
            self.status_bar.showMessage("Import already in progress…", 3000)
            return
        self._set_import_busy(True)
        self.status_bar.showMessage(f"Importing {path.name}…", 3000)
        self._import_pool.start(_MediaProbeWorker(path, self._import_signals))

    def _on_import_probe_ready(self, path_str: str, info) -> None:
        self._set_import_busy(False)
        self._import_single_file(Path(path_str), info=info)

    def _on_import_probe_failed(self, _path_str: str, message: str) -> None:
        self._set_import_busy(False)
        self.status_bar.showMessage(f"Error loading media: {message}", 5000)

    def _start_bulk_import(self, paths, append_to_timeline: bool = False) -> None:
        paths = list(paths or [])
        if not paths:
            return
        if self._import_pending:
            self.status_bar.showMessage("Import already in progress…", 3000)
            return
        existing = set()
        for clip in self._project.media_clips:
            try:
                existing.add(str(Path(clip.path).resolve()))
            except Exception:
                existing.add(str(clip.path))
        self._import_bin_id = self._media_bin_panel.active_bin_id()
        self._import_append = bool(append_to_timeline)
        self._set_import_busy(True)
        self.status_bar.showMessage("Importing…", 3000)
        self._import_pool.start(
            _BulkProbeWorker(paths, existing, self._import_signals)
        )

    def _on_bulk_progress(self, index: int, total: int, name: str) -> None:
        self.status_bar.showMessage(f"Importing {index}/{total} — {name}", 3000)

    def _on_bulk_finished(self, records, skipped: int, failed: int) -> None:
        self._set_import_busy(False)
        append_to_timeline = bool(getattr(self, "_import_append", False))
        self._import_append = False
        imported = 0
        created = []
        for rec in records or []:
            self._import_seq += 1
            clip = MediaClip(
                id=f"m{self._import_seq}",
                name=rec["name"],
                path=Path(rec["path"]),
                duration=rec["duration"],
                resolution=rec["resolution"],
                fps=rec["fps"],
                format=rec["format"],
                size=rec["size"],
                imported_at=datetime.now(),
                bin_id=self._import_bin_id,
                **_stream_fields(rec),
            )
            self._project.add_clip(clip)
            created.append(clip)
            imported += 1
        if imported:
            self._media_bin_panel.set_clips(self._project.media_clips)
            self.mark_dirty()
        message = (
            f"Imported {imported}, skipped {skipped} "
            f"(already in project), failed {failed}"
        )
        if append_to_timeline and created:
            added = self._append_project_clips(created)
            if added:
                message += f"; added {added} to timeline"
        self.status_bar.showMessage(message, 8000)
        for _clip in created:
            self._queue_auto_proxy(_clip)

    def _import_single_file(self, path, info=None) -> None:
        """Single-file import (D5): player side-effects + V+A append.

        ``info`` carries an already-probed result dict (async path);
        without it this probes synchronously (programmatic/test use).
        """
        path = Path(path)
        self.file_status.setText(f"File: {path.name}")
        self.export_btn.setEnabled(True)
        # Load the chosen media into the player and the source monitor
        try:
            if info is None:
                info = get_media_info(str(path))
            _preview_arg = None
            try:
                _resolved = self._proxy_manager.resolve(path)
                if _resolved is not None and Path(_resolved) != path:
                    _preview_arg = str(_resolved)
            except Exception:
                _preview_arg = None
            self._video_player.load_media(path, preview_path=_preview_arg)
            if self._monitor_panel is not None:
                self._monitor_panel.set_source_media(
                    str(path), info=info, preview_path=_preview_arg
                )
            media_fps = float(info.get("fps", 30.0) or 30.0)
            self._project.settings["fps"] = media_fps
            if self._timeline_panel is not None:
                self._timeline_panel.set_fps(media_fps)
            self._sync_preview_project()
            duration_ms = int(info.get("duration", 0) * 1000)
            self._import_seq += 1
            base = {
                "name": path.name,
                "path": str(path),
                "duration": duration_ms,
                "source_duration_ms": duration_ms,
                "format": info.get("format", ""),
            }
            if self._timeline_panel is not None and duration_ms > 0:
                # Append after the existing content on each track instead of
                # always at 0, where every import after the first silently
                # collided with the first clip and never reached the timeline.
                # Phase 3 (Step 3.1): append to the source patch targets;
                # an OFF target keeps the media bin-only (Premiere-style).
                video_target = self._timeline_panel.video_target()
                audio_target = self._timeline_panel.audio_target()
                notes = []
                _has_video = info.get("has_video", True)
                _has_audio = info.get("has_audio", True)
                if video_target is not None and _has_video:
                    video_pos = self._timeline_panel.track_end_ms(
                        int(video_target)
                    )
                    self._timeline_panel.add_clip_to_timeline(
                        {**base, "id": f"v{self._import_seq}"},
                        int(video_target),
                        video_pos,
                    )
                elif _has_video:
                    notes.append("Video target off — video in bin only")
                if audio_target is not None and _has_audio:
                    audio_pos = self._timeline_panel.track_end_ms(
                        int(audio_target)
                    )
                    self._timeline_panel.add_clip_to_timeline(
                        {**base, "id": f"a{self._import_seq}"},
                        int(audio_target),
                        audio_pos,
                    )
                elif _has_audio:
                    notes.append("Audio target off — audio in bin only")
                if notes:
                    self.status_bar.showMessage("; ".join(notes), 5000)
            from src.app.project import MediaClip

            try:
                file_size = path.stat().st_size
            except OSError:
                file_size = 0
            media_clip = MediaClip(
                id=f"m{self._import_seq}",
                name=path.name,
                path=path,
                duration=float(info.get("duration", 0) or 0),
                resolution=str(info.get("resolution", "1920x1080")),
                fps=float(info.get("fps", 30.0) or 30.0),
                format=str(info.get("format", "") or path.suffix.lstrip(".")),
                size=file_size,
                imported_at=datetime.now(),
                **_stream_fields(info),
            )
            self._project.add_clip(media_clip)
            self._media_bin_panel.set_clips(self._project.media_clips)
            if self._export_panel is not None:
                self._export_panel.set_export_settings(
                    {
                        "input_path": path,
                        "resolution": "1920x1080",
                        "fps": 30,
                    }
                )
            self._sync_program_preview(0)
            self._queue_auto_proxy(media_clip)
        except Exception as exc:  # pragma: no cover
            self.status_bar.showMessage(f"Error loading media: {exc}")

    def handle_import_files(self, append_to_timeline: bool = False) -> None:
        """Toolbar Import…: multi-file picker (D5 single/bulk split)."""
        paths = show_import_files_dialog(self)
        if not paths:
            return
        if len(paths) == 1:
            self._start_import_single(paths[0])
            return
        self._start_bulk_import(paths, append_to_timeline=append_to_timeline)

    def _handle_import_append(self) -> None:
        """File menu: import the picked files and append them in order."""
        self.handle_import_files(append_to_timeline=True)

    def handle_import_folder(self) -> None:
        """File menu Import Folder…: bin-only folder import (D5)."""
        paths = show_import_folder_dialog(self)
        if paths:
            self._start_bulk_import(paths)

    def import_files(self, paths) -> tuple[int, int, int]:
        """Bulk-import *paths* into the bin only (Step 6, D5).

        Files already in the project are skipped; probe failures
        are counted separately. Returns (imported, skipped, failed).
        Nothing is appended to the timeline.
        """
        bin_id = self._media_bin_panel.active_bin_id()
        existing = {
            str(Path(clip.path).resolve()) for clip in self._project.media_clips
        }
        seen: set = set()
        imported = skipped = failed = 0
        _created = []
        paths = list(paths or [])
        total = len(paths)
        for index, raw in enumerate(paths, 1):
            p = Path(raw)
            try:
                key = str(p.resolve())
            except Exception:
                key = str(p)
            if key in existing or key in seen:
                skipped += 1
                continue
            seen.add(key)
            self.status_bar.showMessage(
                f"Importing {index}/{total} — {p.name}", 3000
            )
            if not p.is_file():
                failed += 1
                continue
            try:
                info = get_media_info(str(p))
                duration = float(info.get("duration", 0) or 0)
            except Exception:
                failed += 1
                continue
            if duration <= 0:
                failed += 1
                continue
            self._import_seq += 1
            try:
                size = p.stat().st_size
            except OSError:
                size = 0
            _clip = MediaClip(
                id=f"m{self._import_seq}",
                name=p.name,
                path=p,
                duration=duration,
                resolution=str(info.get("resolution") or ""),
                fps=float(info.get("fps", 0) or 0),
                format=str(info.get("format") or p.suffix.lstrip(".")),
                size=size,
                imported_at=datetime.now(),
                bin_id=bin_id,
                **_stream_fields(info),
            )
            self._project.add_clip(_clip)
            _created.append(_clip)
            existing.add(key)
            imported += 1
        if imported:
            self._media_bin_panel.set_clips(self._project.media_clips)
            self.mark_dirty()
        self.status_bar.showMessage(
            f"Imported {imported}, skipped {skipped} (already in project), failed {failed}",
            8000,
        )
        for _clip in _created:
            self._queue_auto_proxy(_clip)
        return imported, skipped, failed

    def handle_export(self) -> None:
        """Export through the ExportPanel so both entries share one code path.

        The toolbar entry contributes the trim range and output dialog; the
        panel owns the guard, worker, progress bar and Cancel button.
        """
        # Gather trim range from player
        trim_range = self._video_player.get_trim_range()
        # Input path – the player stores the loaded media path as a private attr
        input_path = getattr(self._video_player, "_media_path", Path(""))
        sequence = self._sequence_export_data()
        has_timeline = bool(sequence and sequence.get("clips"))
        if (not input_path or not input_path.is_file()) and not has_timeline:
            self.status_bar.showMessage("No valid media loaded for export.")
            return
        if not input_path or not input_path.is_file():
            input_path = Path(sequence["clips"][0]["path"])

        settings = show_export_dialog(
            input_path,
            trim_range_ms=trim_range,
            parent=self,
        )
        if settings is None:
            return

        # Convert trim range (ms) to start/duration (seconds) if applicable
        trim_in, trim_out = trim_range
        if trim_out > trim_in:
            settings["start_sec"] = trim_in / 1000.0
            settings["duration_sec"] = (trim_out - trim_in) / 1000.0

        # The export panel owns every effect control; the dialog contributes
        # the output path and preset. Merge them into one settings dict.
        settings = merge_export_settings(
            self._export_panel.current_settings(), settings
        )
        # The merge only carries output_path and preset keys from the dialog,
        # so the resolved source must be set after it.
        settings["input_path"] = str(input_path)
        if trim_out > trim_in:
            settings["range_in_ms"] = int(trim_in)
            settings["range_out_ms"] = int(trim_out)

        # One execution path: the panel owns guard, worker, progress, cancel.
        self._export_panel.set_export_settings(settings)
        self._export_panel._start_export()
        # Trim is per-export; drop it so later panel exports use the full clip.
        for key in ("start_sec", "duration_sec", "range_in_ms", "range_out_ms"):
            self._export_panel._current_settings.pop(key, None)

    def _on_export_started(self) -> None:
        """Mirror the shared export path's busy state on the toolbar."""
        self.import_btn.setEnabled(False)
        self.export_btn.setEnabled(False)

    def _on_export_completed(self, _ok: bool, _message: str) -> None:
        """Re-enable the toolbar once the shared export path finishes."""
        self.import_btn.setEnabled(True)
        self.export_btn.setEnabled(True)

    # ------------------------------------------------------------------
    # Video player integration hook
    # ------------------------------------------------------------------

    def set_video_player(self, widget: "VideoPlayerWidget") -> None:
        """Assign a VideoPlayerWidget into the central viewport.

        Parameters
        ----------
        widget: VideoPlayerWidget
            The player widget to display in the main window's viewport.
        """
        self._video_player = widget
        if self._video_player is None or self._main_splitter is None:
            return
        old = self._main_splitter.widget(0)
        if old is not None:
            old.setParent(None)
            old.deleteLater()
        self._main_splitter.insertWidget(0, self._video_player, 1)

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def _confirm_close(self) -> bool:
        """Ask what to do with unsaved changes before closing."""
        answer = QMessageBox.question(
            self,
            "Unsaved Changes",
            "Save changes before closing?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if answer == QMessageBox.Cancel:
            return False
        if answer == QMessageBox.Discard:
            return True
        return bool(self.save_project())

    def _dismiss_visible_dialogs(self) -> int:
        """Close visible top-level dialogs (e.g. Export Complete).

        A modal informational dialog otherwise swallows the user's
        quit request: clicking the main window's X (or WM_CLOSE)
        appears to do nothing until the dialog is acknowledged.
        Dismissing them first makes quit work from any state.
        Returns the number of dialogs closed.
        """
        closed = 0
        for widget in QApplication.topLevelWidgets():
            if (
                widget is not self
                and isinstance(widget, QDialog)
                and widget.isVisible()
            ):
                widget.close()
                closed += 1
        return closed

    def closeEvent(self, event) -> None:
        """Handle window close event.

        Stops any active export thread and notifies the main loop
        that cleanup is complete.
        """
        self._dismiss_visible_dialogs()
        if self._dirty and not self._confirm_close():
            event.ignore()
            return
        # Stop any active export through the shared panel path
        if self._export_panel is not None:
            self._export_panel.shutdown()
        EXPORT_GUARD.release()
        if self._timeline_panel is not None:
            self._timeline_panel.shutdown()
        if self._preview_engine is not None:
            self._preview_engine.shutdown()
        import_pool = getattr(self, "_import_pool", None)
        if import_pool is not None:
            import_pool.clear()
            import_pool.waitForDone(2000)
        proxy_pool = getattr(self, "_proxy_pool", None)
        if proxy_pool is not None:
            proxy_pool.clear()
            proxy_pool.waitForDone(2000)
        _pending = getattr(self, "_pending_proxies", None)
        if _pending is not None:
            _pending.clear()
        # Stop media playback
        if self._video_player:
            self._video_player._media_player.stop()
        if self._monitor_panel:
            self._monitor_panel.stop_all()
        application = QApplication.instance()
        if application is not None:
            application.removeEventFilter(self)
        # Notify cleanup complete
        self.cleanup_finished.emit()
        event.accept()