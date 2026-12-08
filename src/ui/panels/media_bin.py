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

from PySide6.QtCore import Qt, Signal, QUrl, QObject, QRunnable, QThreadPool
from PySide6.QtCore import QMimeData
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QLabel,
    QSizePolicy,
    QScrollArea,
    QFrame,
)

from src.ui.panels.base_panel import BasePanel
from src.app.project import MediaClip
from src.core.media_cache import MediaAssetCache
from src.ui.colors import expand

logger = logging.getLogger(__name__)

# Details-well thumbnails are generated at 2x and scaled down by the label.
_THUMB_WIDTH = 320
_THUMB_HEIGHT = 180
_THUMB_CACHE_MAX = 64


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
        mime.setData("application/x-talib-clip", paths[0].encode("utf-8"))
        return mime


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

    def __init__(self, parent: Optional[QWidget] = None):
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

        # Clip list (drag mime carries file URLs via _ClipListWidget)
        self._clip_list = _ClipListWidget(self._clip_by_id)
        self._clip_list.setSelectionMode(QListWidget.SingleSelection)
        self._clip_list.setDragEnabled(True)
        self._clip_list.itemClicked.connect(self._on_clip_clicked)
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
        """Wire up internal signals.
        """
        # Connect to project updates when available
        pass

    def set_clips(self, clips: List[MediaClip]) -> None:
        """Set the clips to display in the bin.
        """
        self._clips = clips
        self._clip_list.clear()
        for clip in clips:
            item = QListWidgetItem(f"{clip.name} ({clip.format})")
            item.setData(Qt.UserRole, clip.id)
            item.setFlags(item.flags() | Qt.ItemIsDragEnabled)
            self._clip_list.addItem(item)
        self._update_details()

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

    def _on_clip_clicked(self, item: QListWidgetItem) -> None:
        """Handle clip selection.
        """
        clip = self._clip_by_id(item.data(Qt.UserRole))
        if clip is not None:
            self._selected_clip = clip
            self.clip_selected.emit(clip.to_dict())
            self._update_details()

    def _update_details(self) -> None:
        """Update the details panel based on selected clip.
        """
        clip = self._selected_clip
        if not clip:
            self._detail_name.setText("Select a clip to view details")
            self._detail_info.setText("")
            self._detail_thumbnail.setPixmap(QPixmap())
            self._detail_thumbnail.setStyleSheet(expand("background-color: var(--bg-dark); border: 1px solid var(--border-dark);"))
            return

        self._detail_name.setText(f"{clip.name}")
        self._detail_info.setText(
            f"Duration: {clip.duration:.2f}s\n"
            f"Resolution: {clip.resolution}\n"
            f"Format: {clip.format}\n"
            f"Size: {clip.size / (1024*1024):.2f} MB"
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

    def _request_thumbnail(self, clip: MediaClip) -> None:
        """Show the cached thumbnail for *clip*, or queue its generation."""
        key = str(clip.path)
        if key in self._thumb_cache:
            self._thumb_cache.move_to_end(key)
            cached = self._thumb_cache[key]
            if cached is not None:
                self._apply_thumbnail(cached)
            return
        if key in self._thumb_pending:
            return
        if not Path(key).is_file():
            self._store_thumb_cache(key, None)
            return
        self._thumb_pending.add(key)
        self._thumb_pool.start(
            _ThumbnailWorker(self._asset_cache, key, self._thumb_signals)
        )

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
        selected = self._selected_clip
        if result is not None and selected is not None and str(selected.path) == key:
            self._apply_thumbnail(result)