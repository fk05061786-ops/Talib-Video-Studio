"""Media Bin panel for Talib Video Studio.

Displays imported clips with metadata and provides selection/drag
functionality. Uses Premiere Pro-inspired dark theme.
"""

from __future__ import annotations

import logging
import os
from collections import OrderedDict
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, Signal, QUrl, QObject, QRunnable, QThreadPool, QSize
from PySide6.QtCore import QMimeData
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QWidget,
    QButtonGroup,
    QComboBox,
    QInputDialog,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QScrollArea,
    QFrame,
    QSlider,
    QVBoxLayout,
    QHBoxLayout,
)

from src.ui.panels.base_panel import BasePanel
from src.app.project import Bin, MediaClip
from src.core.media_cache import MediaAssetCache
from src.ui.colors import PALETTE, expand
from src.ui.dialogs import ClipPropertiesDialog

logger = logging.getLogger(__name__)

# Details-well thumbnails are generated at 2x and scaled down by the label.
_THUMB_WIDTH = 320
_THUMB_HEIGHT = 180
_THUMB_CACHE_MAX = 64

# Project-panel view state (Step 2): persisted inside ``document.view``
# under the "media_bin" key — see MediaBinPanel.view_state(). The saved
# clips/bins themselves live in the separate top-level ``media_bin``
# document key (Step 1) and are not touched here.
_VIEW_LIST = "list"
_VIEW_ICON = "icon"
_BIN_ALL = "all"
_BIN_UNSORTED = "unsorted"
_ICON_SIZE_MIN = 48
_ICON_SIZE_MAX = 192
_ICON_SIZE_DEFAULT = 96
_SORTS = (
    ("name", "Name A–Z"),
    ("duration_asc", "Duration ↑"),
    ("duration_desc", "Duration ↓"),
    ("size", "Size"),
    ("fps", "FPS"),
    ("date", "Date Imported"),
)
_SORT_KEYS = frozenset(key for key, _label in _SORTS)

# Checked-toggle styling: theme.qss styles plain QPushButtons but has no
# :checked rule outside toolbars, so the toggle rows carry this locally
# (token-based, kept with the other expand() stylesheets).
_TOGGLE_CHECKED_CSS = expand(
    "QPushButton:checked { background-color: var(--selected);"
    " color: var(--panel-header-fg); border-color: var(--accent-blue); }"
)


def _clip_label(clip) -> str:
    """Display label for *clip* (rename if set, else file name)."""
    label = getattr(clip, "label", "") or ""
    if label:
        return str(label)
    name = getattr(clip, "name", "") or ""
    if name:
        return str(name)
    try:
        return Path(getattr(clip, "path", "")).name
    except Exception:
        return ""


def _float_or_0(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _int_or_0(value) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _fmt_fps(value) -> str:
    fps = _float_or_0(value)
    if abs(fps - round(fps)) < 0.005:
        return f"{int(round(fps))}fps"
    text = f"{fps:.2f}".rstrip("0").rstrip(".")
    return f"{text}fps"


def _fmt_size(value) -> str:
    size = _int_or_0(value)
    if size <= 0:
        return "0 KB"
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    return f"{size / 1024:.1f} KB"


def _date_key(clip) -> str:
    imported_at = getattr(clip, "imported_at", None)
    if imported_at is None:
        return ""
    isoformat = getattr(imported_at, "isoformat", None)
    try:
        return str(isoformat()) if callable(isoformat) else str(imported_at)
    except Exception:
        return ""


def _duration_badge(clip) -> str:
    """Premiere-style icon-view duration badge: ``HH:MM:SS``."""
    total = int(round(max(0.0, _float_or_0(getattr(clip, "duration", 0)))))
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def _list_item_text(clip) -> str:
    """One-line List-mode text: ``label • 12.50s • 30fps • 1920x1080 • 4.2 MB``."""
    parts = [
        _clip_label(clip),
        f"{_float_or_0(getattr(clip, 'duration', 0)):.2f}s",
        _fmt_fps(getattr(clip, "fps", 0)),
    ]
    resolution = str(getattr(clip, "resolution", "") or "")
    if resolution:
        parts.append(resolution)
    parts.append(_fmt_size(getattr(clip, "size", 0)))
    return " • ".join(parts)


class _ClipListWidget(QListWidget):
    """Media Bin list whose drag mime carries the clip's file path.

    A plain QListWidget drag emits only the default item-model mime
    (the item's UserRole clip id), which the timeline drop handler
    cannot resolve to a file. Overriding ``mimeData`` here — where Qt's
    drag initiation actually asks — emits file URLs plus the
    ``application/x-talib-clip`` format the timeline accepts.
    """

    def __init__(self, clip_lookup, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._clip_lookup = clip_lookup

    def mimeData(self, indexes):  # noqa: N802 (Qt override name)
        # Qt's drag initiation calls QListWidget.mimeData with a list of
        # QListWidgetItem; direct callers may pass QModelIndex instead.
        paths = []
        for entry in indexes:
            item = (
                entry
                if isinstance(entry, QListWidgetItem)
                else self.item(entry.row())
            )
            if item is None:
                continue
            clip = self._clip_lookup(item.data(Qt.UserRole))
            if clip is not None:
                paths.append(str(Path(clip.path).resolve()))
        if not paths:
            items = [
                item
                for item in (
                    entry
                    if isinstance(entry, QListWidgetItem)
                    else self.item(entry.row())
                    for entry in indexes
                )
                if item is not None
            ]
            return super().mimeData(items)
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(path) for path in paths])
        # All paths, newline-joined: drop targets that only read this flavor
        # (e.g. bin rows, external tools) must get every dragged clip, not
        # just the first. Single-clip drags keep the exact old payload.
        mime.setData("application/x-talib-clip", "\n".join(paths).encode("utf-8"))
        return mime


def _mime_is_clip_drag(mime) -> bool:
    return mime is not None and (
        mime.hasUrls() or mime.hasFormat("application/x-talib-clip")
    )


class _BinButton(QPushButton):
    """Bin filter row that also accepts media-bin clip drags (Step 3).

    Uses the widget drag handlers (``dragEnterEvent``/``dropEvent``) —
    the delivery path Qt's drag manager uses — rather than an event
    filter on the panel. ``_bin_id`` is None for the Unsorted row; real
    bin rows pass their bin id to the drop callback.
    """

    def __init__(self, text, bin_id, parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self._bin_id = bin_id
        self._on_bin_drop = None
        self._on_bin_rename = None
        self.setAcceptDrops(True)

    def _set_hover(self, hovered: bool) -> None:
        self.setProperty("dropHover", hovered)
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    def dragEnterEvent(self, event) -> None:  # noqa: N802 (Qt override name)
        if _mime_is_clip_drag(event.mimeData()):
            event.acceptProposedAction()
            self._set_hover(True)
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802 (Qt override name)
        if _mime_is_clip_drag(event.mimeData()):
            event.acceptProposedAction()
            self._set_hover(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 (Qt override name)
        self._set_hover(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 (Qt override name)
        self._set_hover(False)
        if self._on_bin_drop is not None:
            self._on_bin_drop(self._bin_id, event.mimeData())
        event.acceptProposedAction()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 (Qt override name)
        if self._bin_id is not None and self._on_bin_rename is not None:
            self._on_bin_rename(self._bin_id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class _ThumbnailSignals(QObject):
    """Signals emitted by a background Media Bin thumbnail worker."""

    ready = Signal(str, object)


class _ThumbnailWorker(QRunnable):
    """Generate one clip thumbnail off the GUI thread.

    Returns filesystem paths only; ``QPixmap`` objects are created in the
    GUI thread when the result is applied (same pattern as the timeline
    asset workers).
    """

    def __init__(self, cache: MediaAssetCache, path: str, signals: _ThumbnailSignals) -> None:
        super().__init__()
        self._cache = cache
        self._path = path
        self._signals = signals

    def run(self) -> None:
        try:
            result = self._cache.thumbnails(
                self._path, count=1, width=_THUMB_WIDTH, height=_THUMB_HEIGHT
            )
        except Exception:
            logger.exception("Media Bin thumbnail generation failed for %s", self._path)
            result = []
        self._signals.ready.emit(self._path, list(result))


class MediaBinPanel(BasePanel):
    """Media Bin panel displaying imported clips.

    Emits ``clip_selected`` when a clip is selected and ``clip_dropped``
    when a clip is dragged onto the timeline.
    """

    clip_selected = Signal(dict)
    clip_dropped = Signal(dict, int)
    # Step 3 bin intent: the panel owns only view state; MainWindow mutates
    # the Project (add_bin/rename_bin/remove_bin/move_clips) on these.
    bin_created = Signal(str)
    rename_bin_requested = Signal(str, str)
    delete_bin_requested = Signal(str)
    move_clips_requested = Signal(list, object)
    # Step 4 bulk intent: MainWindow confirms (remove) / generates (proxy).
    remove_clips_requested = Signal(list)
    proxy_clips_requested = Signal(list)
    add_clips_to_timeline_requested = Signal(list)
    # Step 5 clip intent: rename (display name only) / reveal in Explorer.
    rename_clip_requested = Signal(str, str)
    reveal_clip_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        # View state must exist before super().__init__ runs setup_ui().
        self._clips: List[MediaClip] = []
        self._bins: List[Bin] = []
        self._bin_buttons: dict = {}
        self._selected_clip: Optional[MediaClip] = None
        self._view_mode = _VIEW_LIST
        self._sort_mode = "name"
        self._search_text = ""
        self._bin_filter = _BIN_ALL
        self._icon_size = _ICON_SIZE_DEFAULT
        super().__init__(parent)
        self._clips: List[MediaClip] = []
        self._selected_clip: Optional[MediaClip] = None
        # Bounded LRU of generated thumbnail paths keyed by source path;
        # None means "generation already failed/empty, don't requeue".
        self._thumb_cache: OrderedDict[str, Optional[Path]] = OrderedDict()
        self._thumb_pending: set[str] = set()
        self._asset_cache = MediaAssetCache()
        self._thumb_pool = QThreadPool(self)
        self._thumb_pool.setMaxThreadCount(2)
        self._thumb_signals = _ThumbnailSignals(self)
        self._thumb_signals.ready.connect(self._on_thumbnail_ready)

    def setup_ui(self) -> None:
        """Build the media bin UI with dark theme styling.
        """
        # Main layout
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(4)

        # Header - styled
        header = QLabel("Media Bin")
        header.setObjectName("panel-title")
        header.setStyleSheet(expand("font-weight: bold; font-size: 14px; color: var(--panel-header-fg);"))
        main_layout.addWidget(header)

        # Project-panel toolbar (Step 2): search, sort, view toggle and
        # icon size — Premiere-like stacked rows for the narrow dock.
        toolbar = QFrame()
        toolbar.setStyleSheet(
            expand("QFrame { background-color: var(--bg-mid); border: 1px solid var(--border-dark); }")
            + " "
            + _TOGGLE_CHECKED_CSS
            + expand(" QPushButton { padding: 3px 8px; }")
        )
        toolbar_layout = QVBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(6, 6, 6, 6)
        toolbar_layout.setSpacing(4)

        self._search_edit = QLineEdit()
        self._search_edit.setObjectName("media_bin_search")
        self._search_edit.setPlaceholderText("Search by name…")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setToolTip("Filter clips by name (case-insensitive).")
        toolbar_layout.addWidget(self._search_edit)

        toolbar_row = QHBoxLayout()
        toolbar_row.setContentsMargins(0, 0, 0, 0)
        toolbar_row.setSpacing(4)
        sort_label = QLabel("Sort:")
        sort_label.setStyleSheet(expand("color: var(--text-secondary);"))
        toolbar_row.addWidget(sort_label)
        self._sort_combo = QComboBox()
        self._sort_combo.setObjectName("media_bin_sort")
        for key, label in _SORTS:
            self._sort_combo.addItem(label, key)
        self._sort_combo.setToolTip("Sort the visible clips.")
        self._sort_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        toolbar_row.addWidget(self._sort_combo, 1)
        self._list_view_btn = QPushButton("List")
        self._list_view_btn.setCheckable(True)
        self._list_view_btn.setChecked(True)
        self._list_view_btn.setToolTip("List view")
        self._icon_view_btn = QPushButton("Icon")
        self._icon_view_btn.setCheckable(True)
        self._icon_view_btn.setToolTip("Icon view (thumbnails)")
        self._view_group = QButtonGroup(self)
        self._view_group.setExclusive(True)
        self._view_group.addButton(self._list_view_btn)
        self._view_group.addButton(self._icon_view_btn)
        toolbar_row.addWidget(self._list_view_btn)
        toolbar_row.addWidget(self._icon_view_btn)
        toolbar_layout.addLayout(toolbar_row)

        icon_row = QHBoxLayout()
        icon_row.setContentsMargins(0, 0, 0, 0)
        icon_row.setSpacing(4)
        self._icon_size_label = QLabel("Icon size:")
        self._icon_size_label.setStyleSheet(expand("color: var(--text-secondary);"))
        icon_row.addWidget(self._icon_size_label)
        self._icon_size_slider = QSlider(Qt.Horizontal)
        self._icon_size_slider.setObjectName("media_bin_icon_size")
        self._icon_size_slider.setRange(_ICON_SIZE_MIN, _ICON_SIZE_MAX)
        self._icon_size_slider.setValue(self._icon_size)
        self._icon_size_slider.setEnabled(False)
        self._icon_size_slider.setToolTip("Thumbnail size in Icon view.")
        self._icon_size_slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        icon_row.addWidget(self._icon_size_slider, 1)
        toolbar_layout.addLayout(icon_row)
        main_layout.addWidget(toolbar)

        # Bins strip (Step 3): All/Unsorted pseudo-bins plus one row per real
        # bin (added by set_bins) and a "+ Bin" button. Rows are checkable,
        # mutually exclusive filters; real-bin and Unsorted rows also accept
        # clip drags via their own dropEvent handlers (_BinButton), All Clips
        # is filter-only.
        bins_frame = QFrame()
        bins_frame.setStyleSheet(
            expand("QFrame { background-color: var(--bg-mid); border: 1px solid var(--border-dark); }")
            + " "
            + _TOGGLE_CHECKED_CSS
            + expand(" QPushButton { text-align: left; padding: 4px 8px; }")
            + expand(' QPushButton[dropHover="true"] { border: 1px solid var(--accent-blue); background-color: var(--bg-light); }')
        )
        bins_layout = QVBoxLayout(bins_frame)
        bins_layout.setContentsMargins(6, 6, 6, 6)
        bins_layout.setSpacing(3)
        self._bins_layout = bins_layout
        self._all_bin_btn = QPushButton("All Clips (0)")
        self._all_bin_btn.setCheckable(True)
        self._all_bin_btn.setChecked(True)
        self._all_bin_btn.setToolTip("Show every clip in the project.")
        self._unsorted_bin_btn = _BinButton("Unsorted (0)", None)
        self._unsorted_bin_btn.setCheckable(True)
        self._unsorted_bin_btn.setToolTip(
            "Show clips that are not in any bin. Drop clips here to unsort them."
        )
        self._unsorted_bin_btn._on_bin_drop = self._handle_bin_drop
        self._bin_group = QButtonGroup(self)
        self._bin_group.setExclusive(True)
        self._bin_group.addButton(self._all_bin_btn)
        self._bin_group.addButton(self._unsorted_bin_btn)
        bins_layout.addWidget(self._all_bin_btn)
        bins_layout.addWidget(self._unsorted_bin_btn)
        self._new_bin_btn = QPushButton("+ Bin")
        self._new_bin_btn.setObjectName("media_bin_new_bin")
        self._new_bin_btn.setToolTip("Create a new bin.")
        self._new_bin_btn.clicked.connect(self._on_new_bin_clicked)
        bins_layout.addWidget(self._new_bin_btn)
        main_layout.addWidget(bins_frame)

        # Step 4 bulk actions on the current selection (enabled by
        # _update_action_buttons from _update_details).
        actions_row = QHBoxLayout()
        actions_row.setContentsMargins(0, 0, 0, 0)
        self._remove_btn = QPushButton("Remove from Project")
        self._remove_btn.setObjectName("media_bin_remove")
        self._remove_btn.setToolTip(
            "Remove the selected clip(s) from the project bin."
        )
        self._remove_btn.setEnabled(False)
        self._proxy_btn = QPushButton("Generate Proxy")
        self._proxy_btn.setObjectName("media_bin_proxy")
        self._proxy_btn.setToolTip(
            "Generate proxy media for the selected clip(s)."
        )
        self._proxy_btn.setEnabled(False)
        actions_row.addWidget(self._remove_btn, 1)
        actions_row.addWidget(self._proxy_btn, 1)
        self._add_timeline_btn = QPushButton("Add to Timeline")
        self._add_timeline_btn.setObjectName("media_bin_add_timeline")
        self._add_timeline_btn.setToolTip(
            "Append the selected clip(s) to the timeline targets."
        )
        self._add_timeline_btn.setEnabled(False)
        actions_row.addWidget(self._add_timeline_btn, 1)
        main_layout.addLayout(actions_row)
        self._update_bin_counts()

        # Clip list (drag mime carries file URLs via _ClipListWidget)
        self._clip_list = _ClipListWidget(self._clip_by_id)
        self._clip_list.setObjectName("media_bin_list")
        # MultiSelection (not ExtendedSelection): Ctrl+click toggles one item,
        # Shift+click extends a range — same user behaviour — but in this
        # PySide6/Qt Windows build ExtendedSelection never starts an item drag
        # from real OS mouse events (press-move stays in rubber-band selection
        # state; verified on the built EXE, mimeData never fired). MultiSelection
        # starts drags normally (Bug 3 contract: _ClipListWidget.mimeData).
        self._clip_list.setSelectionMode(QListWidget.MultiSelection)
        self._clip_list.setViewMode(QListView.ListMode)
        self._clip_list.setDragEnabled(True)
        self._clip_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self._clip_list.customContextMenuRequested.connect(
            self._on_clip_context_menu
        )
        self._clip_list.itemClicked.connect(self._on_clip_clicked)
        self._clip_list.itemSelectionChanged.connect(self._on_selection_changed)
        self._clip_list.setMinimumHeight(200)
        self._clip_list.setToolTip(
            "Imported media. Drag a clip onto the timeline to add it."
        )
        self._clip_list.setStyleSheet(expand("background-color: var(--bg-light); border: 1px solid var(--border-mid);"))
        main_layout.addWidget(self._clip_list)

        # Details panel
        self._details_frame = QFrame()
        self._details_frame.setObjectName("panel-container")
        self._details_frame.setStyleSheet(expand("background-color: var(--bg-light); border: 1px solid var(--border-dark);"))
        details_layout = QVBoxLayout(self._details_frame)
        details_layout.setContentsMargins(8, 8, 8, 8)

        self._detail_name = QLabel("Select a clip to view details")
        self._detail_name.setWordWrap(True)
        self._detail_info = QLabel()
        self._detail_thumbnail = QLabel()
        self._detail_thumbnail.setFixedSize(160, 90)
        self._detail_thumbnail.setScaledContents(True)
        self._detail_thumbnail.setStyleSheet(expand("background-color: var(--bg-dark); border: 1px solid var(--border-dark);"))

        details_layout.addWidget(QLabel("Details:", styleSheet=expand("font-weight: bold; color: var(--text-primary);")))
        details_layout.addWidget(self._detail_name)
        details_layout.addWidget(self._detail_info)
        details_layout.addWidget(self._detail_thumbnail)

        main_layout.addWidget(self._details_frame)

    def connect_signals(self) -> None:
        """Wire up internal signals."""
        self._search_edit.textChanged.connect(self._on_search_changed)
        self._sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        self._list_view_btn.toggled.connect(
            lambda checked: self._on_view_toggled(checked, _VIEW_LIST)
        )
        self._icon_view_btn.toggled.connect(
            lambda checked: self._on_view_toggled(checked, _VIEW_ICON)
        )
        self._icon_size_slider.valueChanged.connect(self._on_icon_size_changed)
        self._all_bin_btn.toggled.connect(
            lambda checked: self._on_bin_toggled(checked, _BIN_ALL)
        )
        self._unsorted_bin_btn.toggled.connect(
            lambda checked: self._on_bin_toggled(checked, _BIN_UNSORTED)
        )
        self._remove_btn.clicked.connect(self._on_remove_clicked)
        self._proxy_btn.clicked.connect(self._on_proxy_clicked)
        self._add_timeline_btn.clicked.connect(self._on_add_timeline_clicked)

    def set_clips(self, clips: List[MediaClip]) -> None:
        """Set the master clip list; the view is rebuilt from it."""
        self._clips = list(clips)
        self._rebuild_view()

    def _visible_clips(self) -> List[MediaClip]:
        """Master clips after bin/search filters, in the chosen sort order.

        Only the view is filtered/sorted — ``self._clips`` order (the saved
        order) is never mutated.
        """
        clips = list(self._clips)
        if self._bin_filter == _BIN_UNSORTED:
            clips = [
                clip for clip in clips if getattr(clip, "bin_id", None) is None
            ]
        elif self._bin_filter != _BIN_ALL:
            clips = [
                clip
                for clip in clips
                if getattr(clip, "bin_id", None) == self._bin_filter
            ]
        needle = self._search_text.strip().casefold()
        if needle:
            clips = [
                clip
                for clip in clips
                if needle in _clip_label(clip).casefold()
                or needle in str(getattr(clip, "name", "") or "").casefold()
            ]

        def name_key(clip):
            return (
                _clip_label(clip).casefold(),
                str(getattr(clip, "name", "") or "").casefold(),
            )

        keys = {
            "name": (name_key, False),
            "duration_asc": (lambda c: _float_or_0(getattr(c, "duration", 0)), False),
            "duration_desc": (lambda c: _float_or_0(getattr(c, "duration", 0)), True),
            "size": (lambda c: _int_or_0(getattr(c, "size", 0)), False),
            "fps": (lambda c: _float_or_0(getattr(c, "fps", 0)), False),
            "date": (_date_key, False),
        }
        key_func, reverse = keys.get(self._sort_mode, keys["name"])
        return sorted(clips, key=key_func, reverse=reverse)

    def _rebuild_view(self) -> None:
        """Rebuild list items from the filtered/sorted view.

        Selected clip ids, the current item and the scroll position are
        preserved across the rebuild; ``clip_selected`` is never emitted
        here (only a genuine single click emits it).
        """
        lst = self._clip_list
        selected_ids: List[str] = []
        current_id = None
        for row in range(lst.count()):
            item = lst.item(row)
            if item is None:
                continue
            if item.isSelected():
                selected_ids.append(item.data(Qt.UserRole))
            if item is lst.currentItem():
                current_id = item.data(Qt.UserRole)
        scroll_bar = lst.verticalScrollBar()
        scroll_value = scroll_bar.value() if scroll_bar is not None else 0

        icon_mode = self._view_mode == _VIEW_ICON
        lst.blockSignals(True)
        try:
            lst.clear()
            by_id = {}
            for clip in self._visible_clips():
                if icon_mode:
                    text = f"{_clip_label(clip)}\n{_duration_badge(clip)}"
                else:
                    text = _list_item_text(clip)
                try:
                    exists = Path(clip.path).is_file()
                except Exception:
                    exists = False
                if not exists:
                    text = f"⚠ OFFLINE — {text}"
                item = QListWidgetItem(text)
                if not exists:
                    item.setForeground(QColor(PALETTE["danger"]))
                item.setData(Qt.UserRole, clip.id)
                item.setFlags(item.flags() | Qt.ItemIsDragEnabled)
                item.setToolTip(f"{_clip_label(clip)}\n{clip.path}")
                lst.addItem(item)
                by_id[clip.id] = item
                if icon_mode:
                    self._apply_item_icon(item, clip)
            restored_current = by_id.get(current_id) if current_id else None
            if restored_current is None and selected_ids:
                for clip_id in selected_ids:
                    if clip_id in by_id:
                        restored_current = by_id[clip_id]
                        break
            if restored_current is not None:
                lst.setCurrentItem(restored_current)
            for clip_id in selected_ids:
                restored_item = by_id.get(clip_id)
                if restored_item is not None:
                    restored_item.setSelected(True)
        finally:
            lst.blockSignals(False)
        if scroll_bar is not None:
            scroll_bar.setValue(scroll_value)

        selected = self.get_selected_clips()
        current = self.get_selected_clip()
        self._selected_clip = current or (selected[0] if selected else None)
        self._update_bin_counts()
        self._update_details()

    def _apply_item_icon(self, item: QListWidgetItem, clip: MediaClip) -> None:
        """Show the cached thumbnail icon on *item*, or queue generation."""
        key = str(clip.path)
        if key in self._thumb_cache:
            cached = self._thumb_cache[key]
            if cached is not None:
                self._set_item_icon(item, cached)
            return
        self._queue_thumbnail(key)

    def _set_item_icon(self, item: QListWidgetItem, path: Path) -> None:
        pixmap = QPixmap(str(path))
        if not pixmap.isNull():
            item.setIcon(QIcon(pixmap))

    def _update_bin_counts(self) -> None:
        total = len(self._clips)
        unsorted = sum(
            1 for clip in self._clips if getattr(clip, "bin_id", None) is None
        )
        self._all_bin_btn.setText(f"All Clips ({total})")
        self._unsorted_bin_btn.setText(f"Unsorted ({unsorted})")
        for current_bin in self._bins:
            button = self._bin_buttons.get(current_bin.id)
            if button is not None:
                count = sum(
                    1
                    for clip in self._clips
                    if getattr(clip, "bin_id", None) == current_bin.id
                )
                button.setText(f"{current_bin.name} ({count})")

    # -- Bins (Step 3): rows, CRUD intent, drag-to-bin --------------------

    def set_bins(self, bins) -> None:
        """Set the known bins; rebuild their filter rows (view preserved).

        If the active filter named a bin that no longer exists, the filter
        falls back to All Clips.
        """
        self._bins = list(bins or [])
        known_ids = {current.id for current in self._bins}
        if self._bin_filter not in (_BIN_ALL, _BIN_UNSORTED) and (
            self._bin_filter not in known_ids
        ):
            self._bin_filter = _BIN_ALL
        self._rebuild_bin_rows()
        self._update_bin_counts()
        self._rebuild_view()

    def _rebuild_bin_rows(self) -> None:
        """(Re)create one checkable row button per real bin, before '+ Bin'."""
        for button in self._bin_buttons.values():
            self._bin_group.removeButton(button)
            button.setParent(None)
            button.deleteLater()
        self._bin_buttons = {}
        insert_at = self._bins_layout.count() - 1  # just before the "+ Bin" row
        for current_bin in self._bins:
            button = _BinButton(f"{current_bin.name} (0)", current_bin.id)
            button.setObjectName(f"media_bin_bin_{current_bin.id}")
            button.setCheckable(True)
            button.setToolTip(
                f"Show clips in bin '{current_bin.name}'. "
                "Drop clips here to move them in; right-click to rename or delete."
            )
            button._on_bin_drop = self._handle_bin_drop
            button._on_bin_rename = self._prompt_rename_bin
            button.setContextMenuPolicy(Qt.CustomContextMenu)
            self._bin_group.addButton(button)
            button.toggled.connect(
                lambda checked, bid=current_bin.id: self._on_bin_toggled(checked, bid)
            )
            button.customContextMenuRequested.connect(
                lambda pos, bid=current_bin.id: self._show_bin_context_menu(bid, pos)
            )
            self._bins_layout.insertWidget(insert_at, button)
            insert_at += 1
            self._bin_buttons[current_bin.id] = button
        # Restore the checked row for the active filter, without emitting.
        targets = [self._all_bin_btn, self._unsorted_bin_btn] + list(
            self._bin_buttons.values()
        )
        for control in targets:
            control.blockSignals(True)
        try:
            self._all_bin_btn.setChecked(self._bin_filter == _BIN_ALL)
            self._unsorted_bin_btn.setChecked(self._bin_filter == _BIN_UNSORTED)
            active = self._bin_buttons.get(self._bin_filter)
            if active is not None:
                active.setChecked(True)
        finally:
            for control in targets:
                control.blockSignals(False)

    def _bin_name(self, bin_id) -> str:
        for current_bin in self._bins:
            if current_bin.id == bin_id:
                return current_bin.name
        return ""

    def _on_new_bin_clicked(self) -> None:
        name, accepted = QInputDialog.getText(self, "New Bin", "Bin name:")
        if not accepted:
            return
        name = name.strip()
        if name:
            self.bin_created.emit(name)

    def _prompt_rename_bin(self, bin_id: str) -> None:
        name, accepted = QInputDialog.getText(
            self, "Rename Bin", "Bin name:", text=self._bin_name(bin_id)
        )
        if not accepted:
            return
        name = name.strip()
        if name:
            self.rename_bin_requested.emit(bin_id, name)

    def _prompt_delete_bin(self, bin_id: str) -> None:
        answer = QMessageBox.question(
            self,
            "Delete Bin",
            f"Delete bin '{self._bin_name(bin_id)}'?\n\n"
            "Its clips will move to Unsorted. "
            "The clips themselves will NOT be deleted.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            self.delete_bin_requested.emit(bin_id)

    def _show_bin_context_menu(self, bin_id: str, pos) -> None:
        button = self._bin_buttons.get(bin_id)
        if button is None:
            return
        menu = QMenu(button)
        rename_action = menu.addAction("Rename Bin…")
        rename_action.triggered.connect(lambda: self._prompt_rename_bin(bin_id))
        delete_action = menu.addAction("Delete Bin…")
        delete_action.triggered.connect(lambda: self._prompt_delete_bin(bin_id))
        menu.exec(button.mapToGlobal(pos))

    def _resolve_mime_clip_ids(self, mime) -> List[str]:
        """Map a clip-drag mime to known clip ids (urls first, then x-talib-clip)."""
        paths: List[str] = []
        if mime is not None:
            for url in mime.urls():
                local = url.toLocalFile()
                if local:
                    paths.append(local)
            if not paths and mime.hasFormat("application/x-talib-clip"):
                try:
                    text = bytes(mime.data("application/x-talib-clip")).decode(
                        "utf-8"
                    )
                except Exception:
                    text = ""
                paths.extend(line for line in text.splitlines() if line)
        by_path = {}
        for clip in self._clips:
            try:
                by_path[str(Path(clip.path).resolve())] = clip.id
            except Exception:
                continue
        resolved: List[str] = []
        seen = set()
        for path in paths:
            try:
                key = str(Path(path).resolve())
            except Exception:
                continue
            clip_id = by_path.get(key)
            if clip_id is not None and clip_id not in seen:
                seen.add(clip_id)
                resolved.append(clip_id)
        return resolved

    def _handle_bin_drop(self, bin_id, mime) -> None:
        """Emit move intent for a drop onto a bin row (None bin = Unsorted)."""
        clip_ids = self._resolve_mime_clip_ids(mime)
        if clip_ids:
            self.move_clips_requested.emit(clip_ids, bin_id)

    def _apply_view_controls(self) -> None:
        """Sync toggle buttons, list view mode and slider from state."""
        icon_mode = self._view_mode == _VIEW_ICON
        self._list_view_btn.setChecked(not icon_mode)
        self._icon_view_btn.setChecked(icon_mode)
        self._clip_list.setViewMode(
            QListView.IconMode if icon_mode else QListView.ListMode
        )
        self._clip_list.setIconSize(QSize(self._icon_size, self._icon_size))
        if icon_mode:
            self._clip_list.setGridSize(
                QSize(self._icon_size + 12, self._icon_size + 42)
            )
            self._clip_list.setWordWrap(True)
        else:
            self._clip_list.setGridSize(QSize())
            self._clip_list.setWordWrap(False)
        self._icon_size_slider.setEnabled(icon_mode)
        self._icon_size_slider.setValue(self._icon_size)
        self._icon_size_label.setEnabled(icon_mode)

    def _on_search_changed(self, text: str) -> None:
        self._search_text = text
        self._rebuild_view()

    def _on_sort_changed(self, index: int) -> None:
        data = self._sort_combo.itemData(index)
        if data is None:
            return
        self._sort_mode = str(data)
        self._rebuild_view()

    def _on_view_toggled(self, checked: bool, mode: str) -> None:
        if not checked or mode == self._view_mode:
            return
        self._view_mode = mode
        self._apply_view_controls()
        self._rebuild_view()

    def _on_bin_toggled(self, checked: bool, bin_filter: str) -> None:
        if not checked or bin_filter == self._bin_filter:
            return
        self._bin_filter = bin_filter
        self._rebuild_view()

    def _on_icon_size_changed(self, value: int) -> None:
        self._icon_size = int(value)
        if self._view_mode == _VIEW_ICON:
            self._clip_list.setIconSize(QSize(self._icon_size, self._icon_size))
            self._clip_list.setGridSize(
                QSize(self._icon_size + 12, self._icon_size + 42)
            )

    def active_bin_id(self):
        """Bin id new imports should land in (None for All/Unsorted)."""
        if self._bin_filter in (_BIN_ALL, _BIN_UNSORTED):
            return None
        if any(b.id == self._bin_filter for b in self._bins):
            return self._bin_filter
        return None

    def view_state(self) -> dict:
        """Persistable panel view state for ``document.view['media_bin']``."""
        return {
            "mode": self._view_mode,
            "sort": self._sort_mode,
            "icon_size": int(self._icon_size),
            "selected_bin_id": (
                None if self._bin_filter == _BIN_ALL else self._bin_filter
            ),
        }

    def apply_view_state(self, state) -> None:
        """Apply a saved view state tolerantly (bad values fall back)."""
        if not isinstance(state, dict):
            return
        mode = state.get("mode")
        if mode in (_VIEW_LIST, _VIEW_ICON):
            self._view_mode = mode
        sort = state.get("sort")
        if isinstance(sort, str) and sort in _SORT_KEYS:
            self._sort_mode = sort
        try:
            icon_size = int(float(state.get("icon_size")))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            icon_size = self._icon_size
        self._icon_size = max(_ICON_SIZE_MIN, min(_ICON_SIZE_MAX, icon_size))
        selected_bin = state.get("selected_bin_id")
        known_bin_ids = {current.id for current in self._bins}
        if selected_bin == _BIN_UNSORTED:
            self._bin_filter = _BIN_UNSORTED
        elif isinstance(selected_bin, str) and selected_bin in known_bin_ids:
            self._bin_filter = selected_bin
        else:
            self._bin_filter = _BIN_ALL

        controls = [
            self._sort_combo,
            self._icon_size_slider,
            self._list_view_btn,
            self._icon_view_btn,
            self._all_bin_btn,
            self._unsorted_bin_btn,
        ] + list(self._bin_buttons.values())
        for control in controls:
            control.blockSignals(True)
        try:
            sort_index = self._sort_combo.findData(self._sort_mode)
            if sort_index >= 0:
                self._sort_combo.setCurrentIndex(sort_index)
            self._icon_size_slider.setValue(self._icon_size)
            self._all_bin_btn.setChecked(self._bin_filter == _BIN_ALL)
            self._unsorted_bin_btn.setChecked(self._bin_filter == _BIN_UNSORTED)
            active = self._bin_buttons.get(self._bin_filter)
            if active is not None:
                active.setChecked(True)
        finally:
            for control in controls:
                control.blockSignals(False)
        self._apply_view_controls()
        self._rebuild_view()

    def _clip_by_id(self, clip_id) -> Optional[MediaClip]:
        """Return the bin clip with *clip_id*, or None."""
        for clip in self._clips:
            if clip.id == clip_id:
                return clip
        return None

    def get_selected_clip(self) -> Optional[MediaClip]:
        """Return the currently selected clip.
        """
        item = self._clip_list.currentItem()
        if item:
            return self._clip_by_id(item.data(Qt.UserRole))
        return None

    def get_selected_clips(self) -> List[MediaClip]:
        """Return every selected clip, in row order (Step 2 multi-select)."""
        selected: List[MediaClip] = []
        for row in range(self._clip_list.count()):
            item = self._clip_list.item(row)
            if item is not None and item.isSelected():
                clip = self._clip_by_id(item.data(Qt.UserRole))
                if clip is not None:
                    selected.append(clip)
        return selected

    def _on_selection_changed(self) -> None:
        """Sync the tracked clip from the view selection (no source load)."""
        selected = self.get_selected_clips()
        current = self.get_selected_clip()
        self._selected_clip = current or (selected[0] if selected else None)
        self._update_details()

    def _update_action_buttons(self) -> None:
        """Enable the Step 4 bulk actions only with a non-empty selection."""
        enabled = len(self.get_selected_clips()) > 0
        self._remove_btn.setEnabled(enabled)
        self._proxy_btn.setEnabled(enabled)
        self._add_timeline_btn.setEnabled(enabled)

    def _on_remove_clicked(self) -> None:
        """Emit the selected clip ids (row order) for bulk removal."""
        clip_ids = [clip.id for clip in self.get_selected_clips()]
        if clip_ids:
            self.remove_clips_requested.emit(clip_ids)

    def _on_add_timeline_clicked(self) -> None:
        """Emit the selected clip ids (row order) to append to timeline."""
        clip_ids = [clip.id for clip in self.get_selected_clips()]
        if clip_ids:
            self.add_clips_to_timeline_requested.emit(clip_ids)

    def _on_proxy_clicked(self) -> None:
        """Emit the selected clip paths (row order) for proxy generation."""
        paths = [
            str(clip.path)
            for clip in self.get_selected_clips()
            if getattr(clip, "path", None)
        ]
        if paths:
            self.proxy_clips_requested.emit(paths)

    def _on_clip_context_menu(self, pos) -> None:
        """Right-click menu for a clip item (Step 5).

        Right-clicking an unselected clip selects it first (a
        multi-selection is kept when right-clicking inside it),
        like native file managers.
        """
        item = self._clip_list.itemAt(pos)
        if item is None:
            return
        clip = self._clip_by_id(item.data(Qt.UserRole))
        if clip is None:
            return
        if clip not in self.get_selected_clips():
            self._clip_list.clearSelection()
            item.setSelected(True)
            self._clip_list.setCurrentItem(item)
        targets = self.get_selected_clips() or [clip]
        menu = self._build_clip_menu(clip, targets)
        menu.exec(self._clip_list.viewport().mapToGlobal(pos))

    def _build_clip_menu(self, right_clip, targets) -> QMenu:
        """Build the clip context menu (split out so tests need no exec)."""
        menu = QMenu(self)
        rename_action = menu.addAction("Rename…")
        rename_action.triggered.connect(
            lambda _checked=False: self._prompt_rename_clip(right_clip)
        )
        reveal_action = menu.addAction("Reveal in Explorer")
        reveal_action.triggered.connect(
            lambda _checked=False: self.reveal_clip_requested.emit(
                str(right_clip.path)
            )
        )
        menu.addSeparator()
        count = len(targets)
        add_text = (
            f"Add to Timeline ({count} clips)" if count > 1 else "Add to Timeline"
        )
        add_action = menu.addAction(add_text)
        add_action.triggered.connect(self._on_add_timeline_clicked)
        proxy_text = (
            f"Generate Proxy ({count} clips)" if count > 1 else "Generate Proxy"
        )
        proxy_action = menu.addAction(proxy_text)
        proxy_action.triggered.connect(self._on_proxy_clicked)
        remove_text = (
            f"Remove from Project… ({count} clips)"
            if count > 1
            else "Remove from Project…"
        )
        remove_action = menu.addAction(remove_text)
        remove_action.triggered.connect(self._on_remove_clicked)
        menu.addSeparator()
        props_action = menu.addAction("Properties…")
        props_action.triggered.connect(
            lambda _checked=False: self._show_clip_properties(right_clip)
        )
        return menu

    def _prompt_rename_clip(self, clip) -> None:
        text, ok = QInputDialog.getText(
            self,
            "Rename Clip",
            "Display name:",
            text=getattr(clip, "display_name", "") or clip.name,
        )
        if ok:
            self.rename_clip_requested.emit(clip.id, text.strip())

    def _show_clip_properties(self, clip) -> None:
        proxy_path = (
            Path(clip.path).parent
            / "proxies"
            / f"{Path(clip.path).stem}_proxy.mp4"
        )
        dialog = ClipPropertiesDialog(
            clip.to_dict(),
            proxy_path if proxy_path.is_file() else None,
            self,
        )
        dialog.exec()

    def _on_clip_clicked(self, item: QListWidgetItem) -> None:
        """Handle clip selection.

        A plain (single) click still emits ``clip_selected`` so the source
        monitor loads the clip, exactly as before Step 2. Ctrl/Shift clicks
        that leave a multi-selection never emit it.
        """
        clip = self._clip_by_id(item.data(Qt.UserRole))
        if clip is not None:
            self._selected_clip = clip
            if len(self.get_selected_clips()) <= 1:
                self.clip_selected.emit(clip.to_dict())
            self._update_details()

    def _update_details(self) -> None:
        """Update the details panel based on selected clip.
        """
        self._update_action_buttons()
        selected = self.get_selected_clips()
        if len(selected) > 1:
            self._detail_name.setText(f"{len(selected)} clips selected")
            self._detail_info.setText(
                "\n".join(_clip_label(clip) for clip in selected)
            )
            self._detail_thumbnail.setPixmap(QPixmap())
            self._detail_thumbnail.setStyleSheet(expand("background-color: var(--bg-dark); border: 1px solid var(--border-dark);"))
            return

        clip = self._selected_clip
        if not clip:
            self._detail_name.setText("Select a clip to view details")
            self._detail_info.setText("")
            self._detail_thumbnail.setPixmap(QPixmap())
            self._detail_thumbnail.setStyleSheet(expand("background-color: var(--bg-dark); border: 1px solid var(--border-dark);"))
            return

        self._detail_name.setText(_clip_label(clip))
        try:
            exists = Path(clip.path).is_file()
        except Exception:
            exists = False
        if exists:
            status = "Status: Found"
        else:
            status = f"Status: Missing — file not found\nPath: {clip.path}"
        self._detail_info.setText(
            f"Duration: {clip.duration:.2f}s\n"
            f"Resolution: {clip.resolution}\n"
            f"Format: {clip.format}\n"
            f"Size: {clip.size / (1024*1024):.2f} MB\n"
            f"Bin: {self._bin_name(getattr(clip, 'bin_id', None)) or 'Unsorted'}\n"
            f"{status}"
        )

        # Thumbnail: reused from cache, or generated off the GUI thread
        # and applied by _on_thumbnail_ready when the worker finishes.
        self._detail_thumbnail.setPixmap(QPixmap())
        self._detail_thumbnail.setStyleSheet(expand("background-color: var(--bg-dark); border: 1px solid var(--border-dark);"))
        self._request_thumbnail(clip)

    def _store_thumb_cache(self, key: str, value: Optional[Path]) -> None:
        """Store a thumbnail result in the bounded LRU cache."""
        self._thumb_cache[key] = value
        self._thumb_cache.move_to_end(key)
        while len(self._thumb_cache) > _THUMB_CACHE_MAX:
            self._thumb_cache.popitem(last=False)

    def _queue_thumbnail(self, key: str) -> None:
        """Queue thumbnail generation for *key* unless cached/pending."""
        if key in self._thumb_cache or key in self._thumb_pending:
            return
        if not Path(key).is_file():
            self._store_thumb_cache(key, None)
            return
        self._thumb_pending.add(key)
        self._thumb_pool.start(
            _ThumbnailWorker(self._asset_cache, key, self._thumb_signals)
        )

    def _request_thumbnail(self, clip: MediaClip) -> None:
        """Show the cached thumbnail for *clip*, or queue its generation."""
        key = str(clip.path)
        if key in self._thumb_cache:
            self._thumb_cache.move_to_end(key)
            cached = self._thumb_cache[key]
            if cached is not None:
                self._apply_thumbnail(cached)
            return
        self._queue_thumbnail(key)

    def _apply_thumbnail(self, path: Path) -> None:
        """Apply a generated thumbnail file to the Details well."""
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            return
        scaled = pixmap.scaled(
            max(1, self._detail_thumbnail.width()),
            max(1, self._detail_thumbnail.height()),
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        self._detail_thumbnail.setPixmap(scaled)

    def _on_thumbnail_ready(self, key: str, paths: object) -> None:
        """Receive a worker result; cache it and show it if still relevant."""
        self._thumb_pending.discard(key)
        result = Path(paths[0]) if paths else None  # type: ignore[index]
        self._store_thumb_cache(key, result)
        if result is not None and self._view_mode == _VIEW_ICON:
            for row in range(self._clip_list.count()):
                item = self._clip_list.item(row)
                if item is None:
                    continue
                clip = self._clip_by_id(item.data(Qt.UserRole))
                if clip is not None and str(clip.path) == key:
                    self._set_item_icon(item, result)
        selected = self._selected_clip
        if result is not None and selected is not None and str(selected.path) == key:
            self._apply_thumbnail(result)