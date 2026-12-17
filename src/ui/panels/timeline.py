"""Timeline panel for Talib Video Studio.

Provides a multi-track graphical timeline with direct mouse drag, edge trim,
razor cuts, snapping, optional ripple, zoom and playhead scrubbing, styled
with a Premiere Pro-inspired dark theme.
"""

from __future__ import annotations

import copy
import logging
import math
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import (
    QObject,
    QPointF,
    QRunnable,
    QRectF,
    QThreadPool,
    QTimer,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QPen,
    QPainter,
    QFont,
    QPolygonF,
    QTransform,
    QPixmap,
)
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QFrame,
    QGraphicsView,
    QGraphicsScene,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsPolygonItem,
    QPushButton,
    QToolButton,
    QMenu,
    QInputDialog,
    QSpinBox,
)

from src.ui.colors import active_palette
from src.ui.panels.base_panel import BasePanel
from src.core.audio_meter import compute_meter_level
from src.core.chroma import normalize_chroma
from src.core.grading import normalize_grade
from src.core.text_styles import style_from_dict
from src.ui.widgets.audio_meter import MasterAudioMeter
from src.core.timeline import TimelineItem as CoreItem, TimelineTrack as CoreTrack
from src.core.timecode import format_timecode
from src.core.audio import peaks_to_bars, resample_peaks
from src.core.media_cache import MediaAssetCache
from src.core.transitions import (
    make_transition,
    transition_short_label,
    xfade_type_for,
)
from src.core.integration import keyframes_from_data, keyframes_to_data
from src.core.subtitles import normalize_cue_dict, normalize_cues
from src.core.undo import TimelineState, UndoStack
from src.core.timeline_ops import (
    ms_from_x,
    track_from_y,
    clip_scene_y,
    resolve_press_action,
    scrub_position_ms,
    thumbnail_layout,
    thumbnail_source_rect,
    snap_position,
    overlapping_clip,
    resolve_move,
    resolve_trim,
    ripple_shift,
    razor_segments,
    quantize_to_frame,
    frame_duration_ms,
    zoom_around,
    visible_time_range,
    apply_ripple_plan,
    duplicate_clips,
    ripple_delete_plan,
    roll_edit,
    slip_edit,
    slide_edit,
    trim_clip,
    move_clips,
)


# ------------------------------------------------------------------
# Constants & Styling
# ------------------------------------------------------------------

TRACK_HEADER_WIDTH = 120
TRACK_HEIGHT = 80
RULER_HEIGHT = 30
LANE_TOP_OFFSET = RULER_HEIGHT + 5
MIN_ZOOM = 0.1
MAX_ZOOM = 10.0
EDGE_ZONE_PX = 8
MIN_CLIP_WIDTH_PX = 6

# In-memory asset cache bounds (LRU eviction in _bounded_store).
_WAVEFORM_CACHE_MAX = 128
_THUMBNAIL_CACHE_MAX = 32

logger = logging.getLogger(__name__)


class _AssetWorkerSignals(QObject):
    """Signals emitted by a background timeline-asset worker."""

    ready = Signal(str, str, object, int)


class _AssetWorker(QRunnable):
    """Generate thumbnails or waveform peaks off the GUI thread.

    The worker only returns filesystem paths or numeric peaks. ``QPixmap``
    objects are created in the GUI thread when the result is applied.
    """

    def __init__(
        self,
        cache: MediaAssetCache,
        kind: str,
        key: str,
        params: Dict[str, Any],
        epoch: int,
        signals: _AssetWorkerSignals,
    ) -> None:
        super().__init__()
        self._cache = cache
        self._kind = kind
        self._key = key
        self._params = params
        self._epoch = epoch
        self._signals = signals

    def run(self) -> None:
        try:
            if self._kind == "waveform":
                result = self._cache.waveform(**self._params)
            else:
                result = self._cache.thumbnails(**self._params)
        except Exception:
            logger.exception("Timeline asset generation failed for %s", self._key)
            result = []
        self._signals.ready.emit(self._key, self._kind, result, self._epoch)


class _DropProbeSignals(QObject):
    """Signals emitted by a background drop-probe worker."""

    ready = Signal(str, object)


class _DropProbeWorker(QRunnable):
    """Probe a dropped file with ffprobe off the GUI thread."""

    def __init__(self, path: str, signals: _DropProbeSignals) -> None:
        super().__init__()
        self._path = str(path)
        self._signals = signals

    def run(self) -> None:
        try:
            from src.core.media import get_media_info

            info = get_media_info(self._path)
        except Exception:
            info = {}
        self._signals.ready.emit(self._path, info)


def _bounded_store(cache: "OrderedDict[str, Any]", key: str, value: Any, max_size: int) -> None:
    """Store ``value`` in an LRU dict, evicting oldest entries past ``max_size``."""
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > max_size:
        cache.popitem(last=False)


# ------------------------------------------------------------------
# Graphical Items
# ------------------------------------------------------------------

class VisualClipItem(QGraphicsItem):
    """Graphical representation of a clip on the timeline.

    Dragging the body moves the clip; dragging either edge trims it. All
    decisions are delegated to the owning :class:`TimelinePanel`.
    """

    def __init__(
        self,
        clip_data: Dict,
        panel: Optional["TimelinePanel"] = None,
        parent: Optional[QGraphicsItem] = None,
    ):
        super().__init__(parent)
        self.clip_data = clip_data
        self.panel = panel
        self.ms_to_px = 0.1
        self._drag: Optional[Dict] = None
        self._preview: Optional[tuple] = None
        self.waveform: List[float] = []
        self.thumbnails: List[QPixmap] = []
        self.is_audio = False
        self.transition_in_ms = 0
        self.transition_out_ms = 0
        self.transition_in_kind = ""
        self.transition_out_kind = ""
        self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.setFlag(QGraphicsItem.ItemIsMovable, False)
        self.setAcceptHoverEvents(True)
        self._update_geometry()

    def _update_geometry(self) -> None:
        # boundingRect() depends on w/h: notify the scene BEFORE changing
        # them so its spatial index never keeps a stale rect for this item
        # (a stale index entry becomes a dangling pointer once the item is
        # deleted during undo/razor/delete and aborts on the next event).
        self.prepareGeometryChange()
        duration = int(self.clip_data.get("duration", 1000))
        self.w = max(MIN_CLIP_WIDTH_PX, duration * self.ms_to_px)
        self.h = TRACK_HEIGHT - 10

    def boundingRect(self) -> QRectF:
        return QRectF(0, 0, self.w, self.h)

    def set_thumbnails(self, pixmaps: List[QPixmap]) -> None:
        """Attach cached filmstrip pixmaps for a video clip."""
        self.thumbnails = [pixmap for pixmap in pixmaps if not pixmap.isNull()]
        self.update()

    def paint(self, painter: QPainter, option, widget) -> None:
        # Live gate: a clip's kind follows its CURRENT track, not the
        # flag cached at creation (a clip dragged/moved across the
        # video/audio boundary must re-render as the new kind).
        if self.panel is not None:
            is_audio = self.panel.is_audio_track(
                int(self.clip_data.get("track_index", 0))
            )
        else:
            is_audio = self.is_audio
        if self.isSelected():
            color = QColor(active_palette()["selected"])
        elif is_audio:
            color = QColor(active_palette()["track-audio"])
        else:
            color = QColor(active_palette()["track-video"])
        painter.setBrush(QBrush(color))
        painter.setPen(QPen(color.lighter(125), 1))
        painter.drawRoundedRect(self.boundingRect(), 4, 4)

        hidden = self.panel is not None and self.panel.is_track_hidden(
            int(self.clip_data.get("track_index", 0))
        )
        if hidden:
            painter.setBrush(QBrush(QColor(active_palette()["clip-hidden-overlay"])))
            painter.drawRoundedRect(self.boundingRect(), 4, 4)

        if self.thumbnails:
            tile_width = max(1.0, self.w / len(self.thumbnails))
            tile_height = self.h - 18
            for index, pixmap in enumerate(self.thumbnails):
                crop_x, crop_y, crop_w, crop_h = thumbnail_source_rect(
                    pixmap.width(), pixmap.height(), tile_width, tile_height
                )
                painter.drawPixmap(
                    QRectF(index * tile_width, 14, tile_width, tile_height),
                    pixmap,
                    QRectF(crop_x, crop_y, crop_w, crop_h),
                )
        elif not is_audio:
            painter.setPen(QPen(QColor(active_palette()["track-video"]).lighter(140), 1))
            painter.drawLine(4, 32, max(4, self.w - 4), 32)

        if is_audio and self.waveform:
            buckets = min(len(self.waveform), max(8, int(self.w) // 2))
            peaks = resample_peaks(self.waveform, buckets)
            painter.setPen(QPen(QColor(active_palette()["track-audio"]).lighter(230), 1))
            for x, top, bottom in peaks_to_bars(peaks, self.w - 8, self.h - 22):
                painter.drawLine(4 + x, 18 + top, 4 + x, 18 + bottom)
        elif is_audio:
            painter.setPen(QPen(QColor(active_palette()["track-audio"]).lighter(185), 1))
            painter.drawLine(4, 18 + self.h / 2, 4 + self.w - 8, 18 + self.h / 2)

        if self.transition_in_ms > 0:
            width = min(self.w / 2, self.transition_in_ms * self.ms_to_px)
            painter.fillRect(
                QRectF(0, 0, width, self.h), QBrush(QColor(active_palette()["transition-wash"]))
            )
            # Phase W2 junction badge: accent edge + kind chip so an
            # active transition is visible at a glance on the timeline.
            painter.setPen(QPen(QColor(active_palette()["selected"]), 2))
            painter.drawLine(1.5, 3, 1.5, int(self.h) - 3)
            if width >= 28:
                self._paint_transition_chip(
                    painter, 3.0, transition_short_label(self.transition_in_kind)
                )
        if self.transition_out_ms > 0:
            width = min(self.w / 2, self.transition_out_ms * self.ms_to_px)
            painter.fillRect(
                QRectF(self.w - width, 0, width, self.h),
                QBrush(QColor(active_palette()["transition-wash"])),
            )
            painter.setPen(QPen(QColor(active_palette()["selected"]), 2))
            painter.drawLine(
                self.w - 1.5, 3, self.w - 1.5, int(self.h) - 3
            )
            if width >= 28:
                self._paint_transition_chip(
                    painter,
                    self.w - 27.0,
                    transition_short_label(self.transition_out_kind),
                )

        if self.isSelected():
            painter.setPen(QPen(QColor(active_palette()["selected"]).lighter(175), 2))
            painter.drawLine(3, 4, 3, int(self.h) - 4)
            painter.drawLine(int(self.w) - 3, 4, int(self.w) - 3, int(self.h) - 4)

        painter.setPen(QPen(Qt.white))
        painter.setFont(QFont("Segoe UI", 8))
        label = self.clip_data.get("name", "Clip")
        title = self._title_text()
        if title:
            label = f"{label} — {title}"
        painter.drawText(8, 18, label)

    def _paint_transition_chip(self, painter, x: float, label: str) -> None:
        """Draw the small kind chip marking a transition junction."""
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(active_palette()["selected"])))
        painter.drawRoundedRect(QRectF(x, 3, 24, 12), 3, 3)
        painter.setFont(QFont("Segoe UI", 7, QFont.Bold))
        painter.setPen(QPen(Qt.white))
        painter.drawText(
            QRectF(x, 3, 24, 12), Qt.AlignCenter, label
        )
        painter.setBrush(Qt.NoBrush)

    def _title_text(self) -> str:
        """Return this clip's per-clip title text (C2), or ''."""
        text = self.clip_data.get("text_overlay")
        if text:
            return str(text)
        style = self.clip_data.get("text_style")
        if isinstance(style, dict):
            return str(style.get("text") or "")
        return str(getattr(style, "text", "") or "")

    def mousePressEvent(self, event) -> None:
        panel = self.panel
        track = int(self.clip_data.get("track_index", 0))
        if (
            panel is None
            or panel.current_tool != "select"
            or panel.is_track_locked(track)
        ):
            event.ignore()
            return

        # QGraphicsSceneMouseEvent has no position(); pos() is its scene pos.
        x = event.pos().x()
        if x <= EDGE_ZONE_PX:
            mode = "trim_start"
        elif x >= self.w - EDGE_ZONE_PX:
            mode = "trim_end"
        else:
            mode = "move"

        start = int(self.clip_data.get("start", 0))
        duration = int(self.clip_data.get("duration", 0))
        self._drag = {
            "mode": mode,
            "scene": event.scenePos(),
            "start": start,
            "duration": duration,
            "track": track,
            "y": self.scenePos().y(),
            "old_end": start + duration,
        }
        self._preview = None
        self._undo_before = panel.snapshot()
        if event.modifiers() & Qt.ControlModifier:
            self.setSelected(not self.isSelected())
            panel.notify_clip_selected()
            event.accept()
            return
        if not self.isSelected():
            for other in panel.scene.selectedItems():
                if other is not self:
                    other.setSelected(False)
            self.setSelected(True)
        panel.notify_clip_selected()
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag is None or self.panel is None:
            return
        self.panel.apply_item_drag(self, event.scenePos() - self._drag["scene"])

    def mouseReleaseEvent(self, event) -> None:
        if self._drag is not None and self.panel is not None:
            self.panel.commit_item_drag(self)
        self._drag = None
        self._preview = None
        event.accept()

    def contextMenuEvent(self, event) -> None:
        panel = self.panel
        if panel is None:
            event.ignore()
            return
        track = int(self.clip_data.get("track_index", 0))
        if panel.is_track_locked(track):
            event.ignore()
            return
        if not self.isSelected():
            for other in panel.scene.selectedItems():
                if isinstance(other, VisualClipItem):
                    other.setSelected(False)
            self.setSelected(True)
            panel.notify_clip_selected()
        menu = QMenu()
        if not self.is_audio:
            menu.addAction("Set Clip Title...", lambda: panel.edit_clip_title(self))
            if self._title_text():
                menu.addAction("Clear Clip Title", lambda: panel.set_clip_title(self, ""))
            menu.addSeparator()
        menu.addAction("Delete", lambda: panel.delete_selected(ripple=False))
        menu.addAction("Ripple Delete", lambda: panel.delete_selected(ripple=True))
        menu.exec(event.screenPos())
        event.accept()


class PlayheadItem(QGraphicsLineItem):
    """Vertical playhead line."""

    def __init__(self, scene_height: float):
        super().__init__(0, 0, 0, scene_height)
        self.setPen(QPen(QColor(active_palette()["danger"]), 2))
        self.setZValue(100)


class TimelineView(QGraphicsView):
    """Graphics view that scrubs the ruler and applies the razor tool."""

    def __init__(self, scene, panel: "TimelinePanel"):
        super().__init__(scene)
        self._panel = panel
        self._scrubbing = False
        self.setAcceptDrops(True)

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        """Draw the time ruler band and the empty-state hint overlay."""
        super().drawForeground(painter, rect)
        if not self._panel.clip_count():
            painter.setPen(QColor(active_palette()["text-secondary"]))
            painter.drawText(
                self.viewport().rect(),
                Qt.AlignCenter,
                "Drag media here or use Import Media to start editing",
            )
        self._draw_ruler(painter, rect)

    def _draw_ruler(self, painter: QPainter, rect: QRectF) -> None:
        """Draw the time ruler across the top band of the scene."""
        painter.fillRect(
            QRectF(rect.left(), 0, rect.width(), RULER_HEIGHT),
            QColor(active_palette()["bg-dark"]),
        )
        scale = self._panel._scale()
        if scale <= 0:
            return
        right = rect.left() + rect.width()
        # Phase 3 (Step 3.4): shaded In/Out band on the ruler (visual only;
        # the trim itself lives on the Source Monitor).
        range_in = getattr(self._panel, "_range_in_ms", None)
        range_out = getattr(self._panel, "_range_out_ms", None)
        if (
            range_in is not None
            and range_out is not None
            and range_out > range_in
        ):
            band_fill = QColor(active_palette()["accent-blue"])
            band_fill.setAlpha(70)
            band_x1 = max(float(rect.left()), int(range_in) * scale)
            band_x2 = min(
                float(right), int(range_out) * scale
            )
            if band_x2 > band_x1:
                painter.fillRect(
                    QRectF(band_x1, 0, band_x2 - band_x1, RULER_HEIGHT),
                    band_fill,
                )
                painter.setPen(QPen(QColor(active_palette()["accent-blue"]), 1))
                painter.drawLine(
                    QPointF(band_x1, 0), QPointF(band_x1, RULER_HEIGHT)
                )
                painter.drawLine(
                    QPointF(band_x2, 0), QPointF(band_x2, RULER_HEIGHT)
                )
        painter.setPen(QPen(QColor(active_palette()["border-mid"]), 1))
        painter.drawLine(QPointF(rect.left(), RULER_HEIGHT), QPointF(right, RULER_HEIGHT))
        sec_px = 1000.0 * scale
        step = next(
            (s for s in (1, 2, 5, 10, 30, 60, 120, 300, 600) if s * sec_px >= 56),
            1200,
        )
        first = max(0.0, math.floor((rect.left() / sec_px) / step) * step)
        last = right / sec_px
        tick = first
        while tick <= last:
            x = tick * sec_px
            painter.setPen(QPen(QColor(active_palette()["border-mid"]), 1))
            painter.drawLine(QPointF(x, RULER_HEIGHT - 8), QPointF(x, RULER_HEIGHT))
            minutes, seconds = divmod(int(tick), 60)
            painter.setPen(QColor(active_palette()["text-secondary"]))
            # Clamp the label to the visible band so the leftmost ruler
            # label stays readable instead of being cut off at the edge.
            label_x = max(x + 3.0, rect.left() + 3.0)
            painter.drawText(QPointF(label_x, 12), f"{minutes}:{seconds:02d}")
            mid = tick + step / 2.0
            if mid <= last:
                mid_x = mid * sec_px
                painter.setPen(QPen(QColor(active_palette()["border-dark"]), 1))
                painter.drawLine(
                    QPointF(mid_x, RULER_HEIGHT - 4), QPointF(mid_x, RULER_HEIGHT)
                )
            tick += step

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() or event.mimeData().hasFormat(
            "application/x-talib-clip"
        ):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        # Qt logs "drag leave received before drag enter" when a media-bin
        # drag is cancelled mid-flight; consuming the leave silences it.
        event.accept()

    def dropEvent(self, event) -> None:
        """Import a media file dropped onto a timeline track."""
        mime = event.mimeData()
        paths: List[str] = []
        if mime.hasUrls():
            paths = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
        elif mime.hasFormat("application/x-talib-clip"):
            text = bytes(mime.data("application/x-talib-clip")).decode("utf-8")
            paths = [line for line in text.splitlines() if line]
        if not paths:
            event.ignore()
            return
        scene_pos = self.mapToScene(event.position().toPoint())
        panel = self._panel
        scale = panel._scale()
        position_ms = ms_from_x(scene_pos.x(), scale)
        track_index = track_from_y(
            scene_pos.y(), len(panel._track_headers), top_offset=LANE_TOP_OFFSET
        )
        if panel.is_snap_enabled():
            position_ms = snap_position(
                position_ms, panel._snap_points(), panel._snap_threshold_ms()
            )
        dropped = [p for p in paths if Path(p).is_file()]
        if dropped:
            if not panel._drop_queue and not panel._drop_in_flight:
                panel._drop_track_index = track_index
                panel._drop_position_ms = position_ms
            panel._drop_queue.extend(dropped)
            panel._schedule_drop_probe()
        event.acceptProposedAction()

    def wheelEvent(self, event) -> None:
        """Ctrl+wheel zooms around the cursor; plain wheel scrolls sideways."""
        panel = self._panel
        if event.modifiers() & Qt.ControlModifier:
            cursor_ms = ms_from_x(
                self.mapToScene(event.position().toPoint()).x(), panel._scale()
            )
            factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            panel.zoom_at(factor, cursor_ms)
            event.accept()
            return
        delta = event.angleDelta().x() or event.angleDelta().y()
        bar = self.horizontalScrollBar()
        if bar is not None:
            bar.setValue(bar.value() - int(delta))
            event.accept()
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event) -> None:
        scene_pos = self.mapToScene(event.position().toPoint())
        panel = self._panel
        scale = panel._scale()
        if panel.current_tool == "razor":
            hit = self.scene().itemAt(scene_pos, QTransform())
            if isinstance(hit, VisualClipItem):
                split_ms = ms_from_x(scene_pos.x(), scale)
                if panel.is_snap_enabled():
                    targets = [panel.get_playhead()]
                    targets += panel._snap_points(hit.clip_data.get("id"))
                    split_ms = snap_position(
                        split_ms, targets, panel._snap_threshold_ms()
                    )
                panel.razor_clip(hit.clip_data.get("id"), split_ms)
            event.accept()
            return

        hits = [
            item
            for item in self.scene().items(scene_pos)
            if isinstance(item, VisualClipItem)
        ]
        if resolve_press_action(scene_pos.y(), bool(hits), RULER_HEIGHT) == "clip":
            super().mousePressEvent(event)
            return
        # Ruler band or empty lane: scrub from here and keep dragging.
        self.scene().clearSelection()
        self._scrub_to(scene_pos.x())
        self._scrubbing = True
        event.accept()

    def _scrub_to(self, scene_x: float) -> None:
        """Seek the playhead to *scene_x* with snapping and frame quantize."""
        panel = self._panel
        panel.set_playhead(
            scrub_position_ms(
                scene_x,
                panel._scale(),
                panel._snap_points() if panel.is_snap_enabled() else [],
                panel._snap_threshold_ms() if panel.is_snap_enabled() else 0,
                panel._fps,
                max_ms=panel.timeline_end_ms(),
            ),
            emit=True,
        )

    def mouseMoveEvent(self, event) -> None:
        """Keep scrubbing while the button stays down after a ruler press."""
        if self._scrubbing and event.buttons() & Qt.LeftButton:
            self._scrub_to(self.mapToScene(event.position().toPoint()).x())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._scrubbing:
            self._scrubbing = False
            # Settle the view on the final playhead once the drag ends
            # (scrolling is suppressed while scrubbing, see set_playhead).
            self._panel.scroll_to_ms(self._panel.get_playhead())
            event.accept()
            return
        super().mouseReleaseEvent(event)


# ------------------------------------------------------------------
# Timeline Components
# ------------------------------------------------------------------

class TrackHeader(QFrame):
    """Sidebar header for a timeline track."""

    def __init__(self, name: str, track_type: str = "video"):
        super().__init__()
        self.track_type = track_type
        self.setFixedWidth(TRACK_HEADER_WIDTH)
        self.setFixedHeight(TRACK_HEIGHT)
        self.setObjectName(
            "track-header-video" if track_type == "video" else "track-header-audio"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)

        self.name_label = QLabel(name)
        self.name_label.setObjectName("track-header-name")

        # Phase 3 (Step 3.1): source patch target toggle on the name row
        # (Premiere V1/A1-style), radio per track type, may be turned off.
        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.addWidget(self.name_label)
        name_row.addStretch(1)
        self.target_btn = QToolButton()
        self.target_btn.setText(name)
        self.target_btn.setObjectName("track-target-btn")
        self.target_btn.setCheckable(True)
        self.target_btn.setFixedSize(30, 20)
        self.target_btn.setToolTip(
            f"Source patch target — {track_type} track {name}"
        )
        name_row.addWidget(self.target_btn)
        layout.addLayout(name_row)

        btns = QHBoxLayout()
        self.mute_btn = QToolButton()
        self.mute_btn.setText("M")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setFixedSize(20, 20)
        self.mute_btn.setToolTip("Mute track")
        self.mute_btn.setObjectName("track-mute-btn")

        self.solo_btn = QToolButton()
        self.solo_btn.setText("S")
        self.solo_btn.setCheckable(True)
        self.solo_btn.setFixedSize(20, 20)
        self.solo_btn.setToolTip("Solo track (other audio tracks silent)")
        self.solo_btn.setObjectName("track-solo-btn")

        self.lock_btn = QToolButton()
        self.lock_btn.setText("L")
        self.lock_btn.setCheckable(True)
        self.lock_btn.setFixedSize(20, 20)
        self.lock_btn.setToolTip("Lock track")
        self.lock_btn.setObjectName("track-lock-btn")

        self.visibility_btn = QToolButton()
        self.visibility_btn.setText("V")
        self.visibility_btn.setCheckable(True)
        self.visibility_btn.setChecked(True)
        self.visibility_btn.setToolTip("Track visibility (Shift+H)")
        self.visibility_btn.setObjectName("track-visibility-btn")
        self.visibility_btn.setFixedSize(20, 20)

        btns.addWidget(self.mute_btn)
        btns.addWidget(self.solo_btn)
        btns.addWidget(self.lock_btn)
        btns.addWidget(self.visibility_btn)
        btns.addStretch()
        layout.addLayout(btns)

    def set_name(self, name: str) -> None:
        self.name_label.setText(name)
        target_btn = getattr(self, "target_btn", None)
        if target_btn is not None:
            target_btn.setText(name)
            target_btn.setToolTip(
                f"Source patch target — {self.track_type} track {name}"
            )

    def set_height(self, height: int) -> None:
        self.setFixedHeight(max(40, int(height)))


class TimelinePanel(BasePanel):
    """Main timeline panel with direct clip editing and playhead scrubbing."""

    clip_added = Signal(dict, int, int)
    clip_moved = Signal(dict, int, int)
    clip_trimmed = Signal(dict, int, int)
    clip_title_changed = Signal(dict)
    clip_razored = Signal(str, list)
    clip_selected = Signal(dict)
    clip_removed = Signal(str)
    transition_added = Signal(dict)
    transition_removed = Signal(dict)
    undo_state_changed = Signal(bool, bool)
    playhead_moved = Signal(int)
    track_mute_changed = Signal(int, bool)
    track_solo_changed = Signal(int, bool)
    track_lock_changed = Signal(int, bool)
    track_visibility_changed = Signal(int, bool)
    track_target_changed = Signal(str, int)
    subtitles_changed = Signal(list)

    def __init__(self, parent: Optional[QWidget] = None):
        self._fps = 30.0
        self._hidden_tracks: set[int] = set()
        self._asset_cache = MediaAssetCache()
        self._thumbnail_pixmaps: OrderedDict[str, List[QPixmap]] = OrderedDict()
        self._zoom = 1.0
        self._ms_to_px = 0.1
        self._clips: List[VisualClipItem] = []
        self._track_headers: List[TrackHeader] = []
        self._track_types: List[str] = []
        self._track_height = TRACK_HEIGHT
        self._clipboard: List[Dict] = []
        self._markers: List[Dict] = []
        self._subtitles: List[Dict] = []
        self._marker_items: List[QGraphicsLineItem] = []
        self._transitions: List[Dict] = []
        self._muted_tracks: set[int] = set()
        self._solo_tracks: set[int] = set()
        self._locked_tracks: set[int] = set()
        self._playhead_ms = 0
        self._meter_live = False
        # Phase 3 source patch targets (Premiere V1/A1): track indices or
        # None when that output is off (bin-only). Defaults match the old
        # import behaviour (video track 1, audio track 2).
        self._video_target: Optional[int] = 1
        self._audio_target: Optional[int] = 2
        self._range_in_ms: Optional[int] = None
        self._range_out_ms: Optional[int] = None
        self.current_tool = "select"
        self._snap_enabled = True
        self._ripple_enabled = False
        self._razor_seq = 0
        self._undo_stack = UndoStack()
        self._restoring = False
        self._batching = False
        self._retired_items: List[VisualClipItem] = []
        self._retire_scheduled = False
        self._waveform_cache: OrderedDict[str, List[float]] = OrderedDict()
        self._asset_pending: set[str] = set()
        self._asset_epoch = 0
        super().__init__(parent)
        self._asset_pool = QThreadPool(self)
        self._asset_pool.setMaxThreadCount(2)
        self._asset_signals = _AssetWorkerSignals(self)
        self._asset_signals.ready.connect(self._on_asset_ready)
        self._drop_pool = QThreadPool(self)
        self._drop_pool.setMaxThreadCount(2)
        self._drop_signals = _DropProbeSignals(self)
        self._drop_signals.ready.connect(self._on_drop_probe_ready)
        self._drop_queue: List[str] = []
        self._drop_track_index = 0
        self._drop_position_ms = 0
        self._drop_in_flight = False

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def setup_ui(self) -> None:
        """Construct the visual timeline layout."""
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)

        ctrl_bar = QFrame()
        ctrl_bar.setFixedHeight(34)
        ctrl_bar.setObjectName("timeline-control-bar")
        ctrl_layout = QHBoxLayout(ctrl_bar)
        # Compact margins/spacing keep the marker + zoom controls on screen
        # (and the 24px buttons inside the 34px bar) at normal widths.
        ctrl_layout.setContentsMargins(4, 2, 4, 2)
        ctrl_layout.setSpacing(4)

        self.timecode_lbl = QLabel("00:00:00:00")
        self.timecode_lbl.setObjectName("timecode-display")
        ctrl_layout.addWidget(self.timecode_lbl)
        ctrl_layout.addStretch()

        self._undo_btn = QPushButton("Undo")
        self._undo_btn.setEnabled(False)
        self._undo_btn.clicked.connect(self.undo)
        self._redo_btn = QPushButton("Redo")
        self._redo_btn.setEnabled(False)
        self._redo_btn.clicked.connect(self.redo)
        ctrl_layout.addWidget(self._undo_btn)
        ctrl_layout.addWidget(self._redo_btn)

        # Phase 2 (Step 2.3): tools live on the vertical palette strip
        # left of the tracks (Premiere-style), not in the control bar.
        self._select_tool_btn = QPushButton("V")
        self._select_tool_btn.setObjectName("tool-select")
        self._select_tool_btn.setToolTip("Selection Tool (V)")
        self._select_tool_btn.setFixedSize(32, 32)
        self._select_tool_btn.setCheckable(True)
        self._select_tool_btn.setChecked(True)
        self._select_tool_btn.setAutoExclusive(True)
        self._select_tool_btn.clicked.connect(lambda: self.set_tool("select"))
        self._razor_tool_btn = QPushButton("C")
        self._razor_tool_btn.setObjectName("tool-razor")
        self._razor_tool_btn.setToolTip("Razor Tool (C)")
        self._razor_tool_btn.setFixedSize(32, 32)
        self._razor_tool_btn.setCheckable(True)
        self._razor_tool_btn.setAutoExclusive(True)
        self._razor_tool_btn.clicked.connect(lambda: self.set_tool("razor"))
        self._snap_btn = QPushButton("Snap")
        self._snap_btn.setCheckable(True)
        self._snap_btn.setChecked(True)
        self._snap_btn.clicked.connect(self._toggle_snap)
        self._snap_btn.setToolTip("Snap to clip edges, playhead and markers")
        self._ripple_btn = QPushButton("Ripple")
        self._ripple_btn.setCheckable(True)
        self._ripple_btn.clicked.connect(self._toggle_ripple)
        self._ripple_btn.setToolTip("Ripple trims pull later clips along the track")
        self._xfade_btn = QPushButton("Xfade")
        # clicked() emits a `checked` bool; passing it through would land in
        # add_transition_from_selection(max_duration_ms=False==0) and make
        # every GUI transition fail with zero duration.
        self._xfade_btn.clicked.connect(
            lambda _checked=False: self.add_transition_from_selection()
        )
        self._add_video_track_btn = QPushButton("+V")
        self._add_video_track_btn.clicked.connect(
            lambda: self.add_track("video")
        )
        self._add_audio_track_btn = QPushButton("+A")
        self._add_audio_track_btn.clicked.connect(
            lambda: self.add_track("audio")
        )
        self._rename_track_btn = QPushButton("Rename")
        self._rename_track_btn.clicked.connect(self.rename_track_dialog)
        self._marker_btn = QToolButton()
        self._marker_btn.setText("Marker")
        self._marker_btn.setToolTip("Marker actions")
        self._marker_btn.setPopupMode(QToolButton.InstantPopup)
        marker_menu = QMenu(self._marker_btn)
        marker_menu.addAction("Add Marker", self.add_marker)
        marker_menu.addAction("Rename Marker...", self.rename_marker_dialog)
        marker_menu.addAction("Delete Marker", self.delete_marker_at_playhead)
        self._marker_btn.setMenu(marker_menu)
        self._track_height_spin = QSpinBox()
        self._track_height_spin.setRange(40, 160)
        self._track_height_spin.setValue(TRACK_HEIGHT)
        self._track_height_spin.setToolTip("Track height in pixels")
        self._track_height_spin.setFixedWidth(64)
        self._track_height_spin.valueChanged.connect(self.set_track_height)
        for button in (
            self._snap_btn,
            self._ripple_btn,
            self._xfade_btn,
            self._add_video_track_btn,
            self._add_audio_track_btn,
            self._rename_track_btn,
            self._marker_btn,
        ):
            button.setFixedHeight(24)
            ctrl_layout.addWidget(button)
        ctrl_layout.addWidget(self._track_height_spin)

        zoom_in = QPushButton("+")
        zoom_in.setFixedSize(24, 24)
        zoom_in.setToolTip("Zoom in")
        zoom_in.clicked.connect(self._zoom_in)
        zoom_out = QPushButton("-")
        zoom_out.setFixedSize(24, 24)
        zoom_out.setToolTip("Zoom out")
        zoom_out.clicked.connect(self._zoom_out)
        ctrl_layout.addWidget(zoom_out)
        ctrl_layout.addWidget(zoom_in)

        ctrl_scroll = QScrollArea()
        ctrl_scroll.setWidgetResizable(False)
        ctrl_scroll.setFixedHeight(46)
        ctrl_scroll.setFrameShape(QFrame.NoFrame)
        ctrl_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        ctrl_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        ctrl_scroll.setWidget(ctrl_bar)
        ctrl_scroll.setObjectName("timeline-control-scroll")
        self.layout.addWidget(ctrl_scroll)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("timeline-scroll")

        container = QWidget()
        container_layout = QHBoxLayout(container)
        container_layout.setContentsMargins(0, 0, 0, 0)
        container_layout.setSpacing(0)

        self.headers_vbox = QVBoxLayout()
        self.headers_vbox.setSpacing(0)
        self.headers_vbox.setContentsMargins(0, RULER_HEIGHT, 0, 0)

        self._add_track_header("V2", "video")
        self._add_track_header("V1", "video")
        self._add_track_header("A1", "audio")
        self._add_track_header("A2", "audio")
        self.headers_vbox.addStretch()

        container_layout.addLayout(self.headers_vbox)

        self.scene = QGraphicsScene()
        self.scene.setBackgroundBrush(QBrush(QColor(active_palette()["bg-dark"])))

        self.view = TimelineView(self.scene, self)
        self.view.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.view.setRenderHint(QPainter.Antialiasing)
        self.view.horizontalScrollBar().valueChanged.connect(
            self._refresh_visible_assets
        )

        self.playhead = PlayheadItem(1000)
        self.scene.addItem(self.playhead)

        container_layout.addWidget(self.view)
        scroll.setWidget(container)

        # Phase 2 (Steps 2.3/2.4): fixed vertical tool palette at the
        # left of the tracks and the master audio meter strip at the
        # right end. Both sit outside the horizontal scroll area so
        # they never scroll away with the timeline content.
        palette = QFrame()
        palette.setObjectName("tool-palette")
        palette.setFixedWidth(40)
        palette_layout = QVBoxLayout(palette)
        palette_layout.setContentsMargins(4, 0, 4, 4)
        palette_layout.setSpacing(4)
        palette_layout.addSpacing(RULER_HEIGHT)
        palette_layout.addWidget(self._select_tool_btn)
        palette_layout.addWidget(self._razor_tool_btn)
        palette_layout.addStretch()
        self._tool_palette = palette

        self.audio_meter = MasterAudioMeter(self)

        bottom_row = QWidget()
        bottom_layout = QHBoxLayout(bottom_row)
        bottom_layout.setContentsMargins(0, 0, 0, 0)
        bottom_layout.setSpacing(0)
        bottom_layout.addWidget(palette)
        bottom_layout.addWidget(scroll, 1)
        bottom_layout.addWidget(self.audio_meter)
        self.layout.addWidget(bottom_row)

    def connect_signals(self) -> None:
        pass

    # ------------------------------------------------------------------
    # Tools & settings
    # ------------------------------------------------------------------

    def set_tool(self, tool: str) -> None:
        """Switch between ``select`` and ``razor`` tools."""
        if tool not in ("select", "razor"):
            return
        self.current_tool = tool
        self._select_tool_btn.setChecked(tool == "select")
        self._razor_tool_btn.setChecked(tool == "razor")
        self.view.setCursor(Qt.ArrowCursor if tool == "select" else Qt.SplitHCursor)

    # ------------------------------------------------------------------
    # Master audio meter (Phase 2, Step 2.4)
    # ------------------------------------------------------------------

    def refresh_audio_meter(self) -> None:
        """Recompute the paused-state meter level at the playhead.

        While live preview playback runs, the engine drives the meter
        with decoded PCM peaks instead; this static reading resumes
        when playback stops or the playhead is scrubbed while paused.
        """
        meter = getattr(self, "audio_meter", None)
        if meter is None or getattr(self, "_meter_live", False):
            return
        clips = []
        for item in self._clips:
            data = dict(item.clip_data)
            data["waveform"] = list(getattr(item, "waveform", []) or [])
            clips.append(data)
        level = compute_meter_level(
            clips,
            muted_tracks=self._muted_tracks,
            solo_tracks=self._solo_tracks,
            position_ms=self._playhead_ms,
        )
        meter.set_static_peak(level.peak_linear)

    def set_audio_meter_live(self, live: bool) -> None:
        self._meter_live = bool(live)
        if not self._meter_live:
            self.refresh_audio_meter()

    def set_audio_meter_expanded(self, expanded: bool) -> None:
        meter = getattr(self, "audio_meter", None)
        if meter is not None:
            meter.set_expanded(expanded)

    def _toggle_snap(self) -> None:
        self._snap_enabled = self._snap_btn.isChecked()

    def _toggle_ripple(self) -> None:
        self._ripple_enabled = self._ripple_btn.isChecked()

    def is_snap_enabled(self) -> bool:
        return self._snap_enabled

    def is_ripple_enabled(self) -> bool:
        return self._ripple_enabled

    def set_snap_enabled(self, enabled: bool) -> None:
        self._snap_enabled = bool(enabled)
        self._snap_btn.setChecked(self._snap_enabled)

    def set_ripple_enabled(self, enabled: bool) -> None:
        self._ripple_enabled = bool(enabled)
        self._ripple_btn.setChecked(self._ripple_enabled)

    def set_fps(self, fps: float) -> None:
        """Set the project frame rate used for snapping and seeking."""
        try:
            rate = float(fps)
        except (TypeError, ValueError):
            rate = 30.0
        self._fps = rate if rate > 0 else 30.0

    @property
    def frame_ms(self) -> int:
        return max(1, int(round(frame_duration_ms(self._fps))))

    def _snap_ms(self, position_ms: float, ignore_id: Optional[str] = None) -> int:
        """Snap to nearby clip edges/playhead, then to the frame grid."""
        result = max(0, int(round(position_ms)))
        if self.is_snap_enabled():
            result = snap_position(
                result, self._snap_points(ignore_id), self._snap_threshold_ms()
            )
        return quantize_to_frame(result, self._fps)

    def zoom_at(self, factor: float, anchor_ms: Optional[float] = None) -> None:
        """Zoom smoothly while keeping the anchor (playhead/cursor) in place."""
        scale = self._scale()
        anchor = float(anchor_ms) if anchor_ms is not None else float(self._playhead_ms)
        new_scale, left_ms = zoom_around(anchor, scale, factor, MIN_ZOOM, MAX_ZOOM)
        self._zoom = new_scale / self._ms_to_px
        self._set_zoom(self._zoom)
        bar = self.view.horizontalScrollBar()
        if bar is not None:
            bar.setValue(int(round(left_ms * new_scale)))
        self._refresh_visible_assets()

    def zoom_fit(self) -> None:
        """Fit the whole sequence into the visible timeline width."""
        duration = max(
            [1] + [
                int(item.clip_data.get("start", 0))
                + int(item.clip_data.get("duration", 0))
                for item in self._clips
            ]
        )
        width = max(200, self.view.viewport().width() - 20)
        self._zoom = max(MIN_ZOOM, min(MAX_ZOOM, width / (duration * self._ms_to_px)))
        self._set_zoom(self._zoom)
        bar = self.view.horizontalScrollBar()
        if bar is not None:
            bar.setValue(0)
        self._refresh_visible_assets()

    def scroll_to_ms(self, position_ms: int) -> None:
        """Scroll horizontally so *position_ms* is visible."""
        bar = self.view.horizontalScrollBar()
        if bar is None:
            return
        try:
            pos = float(position_ms)
        except (TypeError, ValueError):
            return
        if not math.isfinite(pos) or pos < 0:
            return
        pos = min(pos, float(self.timeline_end_ms()))
        scale = self._scale()
        x = int(pos * scale)
        left, right = bar.value(), bar.value() + self.view.viewport().width()
        if x < left + 20 or x > right - 40:
            target = max(0, x - self.view.viewport().width() // 3)
            if bar.maximum() > 0:
                target = min(target, bar.maximum())
            bar.setValue(target)

    def _refresh_visible_assets(self) -> None:
        """Load thumbnails/waveforms only for clips near the visible range."""
        scale = self._scale()
        bar = self.view.horizontalScrollBar()
        left_ms = (bar.value() / scale) if bar is not None and scale > 0 else 0
        start, end = visible_time_range(
            left_ms, self.view.viewport().width(), scale, margin_px=300
        )
        for item in self._clips:
            clip_start = int(item.clip_data.get("start", 0))
            clip_end = clip_start + int(item.clip_data.get("duration", 0))
            if clip_end < start or clip_start > end:
                continue
            self._ensure_assets(item)

    def _asset_request(
        self, item: VisualClipItem
    ) -> Optional[tuple[str, str, Dict[str, Any]]]:
        """Describe the asset a clip needs, without generating it."""
        path = str(item.clip_data.get("path", "") or "")
        if not path or not Path(path).is_file():
            return None
        data = item.clip_data
        item.is_audio = self.is_audio_track(
            int(data.get("track_index", 0))
        )
        if item.is_audio:
            in_ms = int(data.get("in_point_ms", 0))
            out_ms = int(data.get("out_point_ms", data.get("duration", 0)))
            key = f"{path}|{in_ms}|{out_ms}"
            return (
                "waveform",
                key,
                {
                    "path": path,
                    "bucket_count": 160,
                    "start_sec": in_ms / 1000.0,
                    "duration_sec": (out_ms - in_ms) / 1000.0,
                },
            )
        key = f"{path}|{int(item.w)}"
        count, thumb_width = thumbnail_layout(int(item.w))
        return (
            "thumbnails",
            key,
            {
                "path": path,
                "count": count,
                "width": thumb_width,
                "height": max(2, thumb_width * 9 // 16),
            },
        )

    def _ensure_assets(self, item: VisualClipItem) -> None:
        """Attach cached assets, or queue generation off the GUI thread."""
        request = self._asset_request(item)
        if request is None:
            return
        kind, key, params = request
        cache = (
            self._waveform_cache
            if kind == "waveform"
            else self._thumbnail_pixmaps
        )
        if key in cache:
            cache.move_to_end(key)
            self._apply_item_asset(item, kind, cache[key])
            return
        pending_key = f"{kind}:{key}"
        if pending_key in self._asset_pending:
            return
        self._asset_pending.add(pending_key)
        worker = _AssetWorker(
            self._asset_cache,
            kind,
            key,
            params,
            self._asset_epoch,
            self._asset_signals,
        )
        self._asset_pool.start(worker)

    def _apply_item_asset(
        self, item: VisualClipItem, kind: str, result: Any
    ) -> None:
        """Apply a ready asset to one clip in the GUI thread."""
        try:
            kind_is_audio = self.is_audio_track(
                int(item.clip_data.get("track_index", 0))
            )
            if kind == "waveform":
                if not kind_is_audio:
                    return  # clip moved to a video track meanwhile
                item.waveform = list(result)
                item.update()
            else:
                if kind_is_audio:
                    return  # clip moved to an audio track meanwhile
                pixmaps = list(result)
                if pixmaps and not isinstance(pixmaps[0], QPixmap):
                    pixmaps = [QPixmap(str(file)) for file in pixmaps]
                item.set_thumbnails(pixmaps)
        except RuntimeError:
            # Clip was removed/deleted before the worker finished.
            return

    def _on_asset_ready(
        self, key: str, kind: str, result: Any, epoch: int
    ) -> None:
        """Receive a worker result and update every clip using it."""
        self._asset_pending.discard(f"{kind}:{key}")
        if epoch != self._asset_epoch:
            return
        if kind == "waveform":
            _bounded_store(
                self._waveform_cache, key, list(result), _WAVEFORM_CACHE_MAX
            )
        else:
            _bounded_store(
                self._thumbnail_pixmaps,
                key,
                [QPixmap(str(file)) for file in result],
                _THUMBNAIL_CACHE_MAX,
            )
        for item in list(self._clips):
            try:
                request = self._asset_request(item)
            except RuntimeError:
                continue
            if request is None or request[1] != key:
                continue
            self._apply_item_asset(item, kind, result)

    def set_asset_bins(self, ffmpeg_bin: str, ffprobe_bin: str) -> None:
        """Point asset generation at verified FFmpeg executables."""
        self._asset_epoch += 1
        self._asset_pool.clear()
        self._asset_pending.clear()
        self._asset_cache = MediaAssetCache(
            ffmpeg_bin=ffmpeg_bin, ffprobe_bin=ffprobe_bin
        )
        self._waveform_cache.clear()
        self._thumbnail_pixmaps.clear()

    def _schedule_drop_probe(self) -> None:
        """Start probing the next queued dropped file, if idle."""
        if self._drop_in_flight or not self._drop_queue:
            return
        self._drop_in_flight = True
        self._drop_pool.start(
            _DropProbeWorker(self._drop_queue[0], self._drop_signals)
        )

    def _on_drop_probe_ready(self, path: str, info) -> None:
        """Add one probed dropped clip (GUI thread), then probe the next."""
        self._drop_in_flight = False
        if self._drop_queue and self._drop_queue[0] == path:
            self._drop_queue.pop(0)
        try:
            duration = int(float((info or {}).get("duration", 0) or 0) * 1000)
        except (TypeError, ValueError):
            duration = 0
        if duration > 0:
            position_ms = int(self._drop_position_ms)
            info_dict = info if isinstance(info, dict) else {}
            # Default True when the probe dict predates stream fields
            # (legacy mocks) so existing drop behaviour is preserved.
            has_video = info_dict.get("has_video", True)
            has_audio = info_dict.get("has_audio", True)
            drop_idx = int(self._drop_track_index)
            drop_type = ""
            try:
                drop_type = str(self._track_types[drop_idx] or "").lower()
            except Exception:
                drop_type = ""
            v_track = self.video_target()
            if v_track is None and drop_type == "video":
                v_track = drop_idx
            a_track = self.audio_target()
            if a_track is None and drop_type == "audio":
                a_track = drop_idx
            base_id = f"clip_{Path(path).stem}_{position_ms}"

            def _data(clip_id: str) -> dict:
                return {
                    "id": clip_id,
                    "name": Path(path).name,
                    "path": path,
                    "duration": duration,
                    "source_duration_ms": duration,
                    "in_point_ms": 0,
                    "out_point_ms": duration,
                    "speed": 1.0,
                }

            added = False
            # A file with video ALWAYS lands a video clip on V1
            # (never silently dropped / audio-only), plus A1 if audio.
            if has_video and v_track is not None:
                if self.add_clip_to_timeline(_data(base_id), v_track, position_ms) is not None:
                    added = True
            if has_audio and a_track is not None and a_track != v_track:
                audio_id = f"{base_id}_a" if has_video else base_id
                if self.add_clip_to_timeline(_data(audio_id), a_track, position_ms) is not None:
                    added = True
            if not added and drop_idx is not None:
                # Fallback: honour the exact drop track (locked/off
                # targets, or legacy info without stream fields).
                if has_video or has_audio:
                    if self.add_clip_to_timeline(_data(base_id), drop_idx, position_ms) is not None:
                        added = True
            if added:
                self._drop_position_ms = position_ms + duration
        self._schedule_drop_probe()

    def shutdown(self) -> None:
        """Stop background asset workers before the panel is destroyed.

        The pool wait is bounded at 2 s so window close never hangs on a
        stuck thumbnail/waveform worker.
        """
        self._asset_epoch += 1
        self._asset_pool.clear()
        self._asset_pending.clear()
        self._asset_pool.waitForDone(2000)
        drop_pool = getattr(self, "_drop_pool", None)
        if drop_pool is not None:
            drop_pool.clear()
            drop_pool.waitForDone(2000)

    def set_track_visibility(self, track_index: int, hidden: bool) -> None:
        """Hide a track visually without muting or deleting its clips."""
        before = self.snapshot()
        if hidden:
            self._hidden_tracks.add(track_index)
        else:
            self._hidden_tracks.discard(track_index)
        for index, header in enumerate(self._track_headers):
            header.visibility_btn.blockSignals(True)
            header.visibility_btn.setChecked(index not in self._hidden_tracks)
            header.visibility_btn.blockSignals(False)
        for item in self._clips:
            item.update()
        self.track_visibility_changed.emit(track_index, hidden)
        self._commit("Hide track" if hidden else "Show track", before)

    def is_track_hidden(self, track_index: int) -> bool:
        return track_index in self._hidden_tracks

    def get_hidden_tracks(self) -> List[int]:
        return sorted(self._hidden_tracks)

    def select_all(self) -> None:
        """Select every clip on editable tracks."""
        for item in self._clips:
            track = int(item.clip_data.get("track_index", 0))
            item.setSelected(not self.is_track_locked(track))
        if self._clips:
            self.notify_clip_selected()

    def select_clips(self, ids: List[str]) -> None:
        """Select clips by id (public API for keyboard shortcuts)."""
        wanted = set(ids)
        for item in self._clips:
            item.setSelected(str(item.clip_data.get("id")) in wanted)
        self.notify_clip_selected()

    def nudge_selected(self, delta_frames: int) -> None:
        """Move selected clips by whole frames with snapping disabled."""
        ids = self.selected_clip_ids()
        if not ids:
            return
        before = self.snapshot()
        shift = delta_frames * self.frame_ms
        self._batching = True
        try:
            for item in list(self._clips):
                if str(item.clip_data.get("id")) not in ids:
                    continue
                self.move_clip(
                    str(item.clip_data.get("id")),
                    int(item.clip_data.get("track_index", 0)),
                    int(item.clip_data.get("start", 0)) + shift,
                )
        finally:
            self._batching = False
        self._commit("Nudge clips", before)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _add_track_header(self, name: str, t_type: str):
        index = len(self._track_headers)
        header = TrackHeader(name, t_type)
        self._track_types.append(t_type)
        header.mute_btn.toggled.connect(
            lambda checked, i=index: self.set_track_mute(i, checked)
        )
        header.solo_btn.toggled.connect(
            lambda checked, i=index: self.set_track_solo(i, checked)
        )
        header.lock_btn.toggled.connect(
            lambda checked, i=index: self.set_track_lock(i, checked)
        )
        header.visibility_btn.toggled.connect(
            lambda checked, i=index: self.set_track_visibility(i, not checked)
        )
        header.target_btn.toggled.connect(
            lambda checked, i=index, t=t_type: self._on_track_target_toggled(
                i, t, checked
            )
        )
        self._track_headers.append(header)
        self.headers_vbox.addWidget(header)
        self._sync_track_buttons()

    def video_target(self) -> Optional[int]:
        """Return the video source patch target track, or None when off."""
        return self._video_target

    def audio_target(self) -> Optional[int]:
        """Return the audio source patch target track, or None when off."""
        return self._audio_target

    def _default_target(self, track_type: str) -> Optional[int]:
        candidates = [
            i for i, t in enumerate(self._track_types) if t == track_type
        ]
        if not candidates:
            return None
        preferred = 1 if track_type == "video" else 2
        return preferred if preferred in candidates else candidates[0]

    def _on_track_target_toggled(
        self, index: int, track_type: str, checked: bool
    ) -> None:
        if self._restoring:
            return
        before = self.snapshot()
        if track_type == "video":
            self._video_target = index if checked else None
        else:
            self._audio_target = index if checked else None
        self._sync_track_buttons()
        self._commit("Track target", before)
        current = (
            self._video_target if track_type == "video" else self._audio_target
        )
        self.track_target_changed.emit(
            track_type, -1 if current is None else int(current)
        )

    def _restore_targets(self, state: TimelineState) -> None:
        for attr, track_type in (
            ("_video_target", "video"),
            ("_audio_target", "audio"),
        ):
            raw = getattr(state, "video_target", None) if track_type == "video" else getattr(state, "audio_target", None)
            if raw is None:
                value = self._default_target(track_type)
            elif int(raw) < 0:
                value = None
            else:
                idx = int(raw)
                if (
                    0 <= idx < len(self._track_types)
                    and self._track_types[idx] == track_type
                ):
                    value = idx
                else:
                    value = self._default_target(track_type)
            setattr(self, attr, value)

    def set_in_out_range(self, in_ms, out_ms) -> None:
        """Set the ruler In/Out band (mirrors the Source Monitor trim)."""
        def _clean(value):
            if value is None:
                return None
            try:
                number = int(value)
            except (TypeError, ValueError):
                return None
            return number if number >= 0 else None

        self._range_in_ms = _clean(in_ms)
        self._range_out_ms = _clean(out_ms)
        view = getattr(self, "view", None)
        if view is not None:
            view.viewport().update()
            view.update()

    def _scale(self) -> float:
        return self._ms_to_px * self._zoom

    def _snap_threshold_ms(self) -> int:
        scale = self._scale()
        return int(EDGE_ZONE_PX / scale) if scale > 0 else 0

    def _snap_points(self, ignore_id: Optional[str] = None) -> List[int]:
        points = {0, self._playhead_ms}
        points.update(int(marker["time_ms"]) for marker in self._markers)
        for item in self._clips:
            data = item.clip_data
            if ignore_id is not None and data.get("id") == ignore_id:
                continue
            start = int(data.get("start", 0))
            points.add(start)
            points.add(start + int(data.get("duration", 0)))
        return sorted(points)

    def _item_data(self, ignore_id: Optional[str] = None) -> List[Dict]:
        return [
            item.clip_data
            for item in self._clips
            if ignore_id is None or item.clip_data.get("id") != ignore_id
        ]

    def _find_item(self, item_id: str) -> Optional[VisualClipItem]:
        return next(
            (i for i in self._clips if i.clip_data.get("id") == item_id), None
        )

    def _set_zoom(self, zoom: float):
        """Apply a bounded zoom factor and rescale placed clips."""
        self._zoom = max(MIN_ZOOM, min(MAX_ZOOM, zoom))
        scale = self._scale()
        for item in self._clips:
            item.ms_to_px = scale
            item._update_geometry()
            item.setPos(
                item.clip_data.get("start", 0) * scale,
                clip_scene_y(
                    int(item.clip_data.get("track_index", 0)),
                    self._track_height,
                    LANE_TOP_OFFSET,
                ),
            )
            item.update()
        self._render_markers()
        self.set_playhead(self._playhead_ms)

    def _zoom_in(self):
        self._set_zoom(self._zoom * 1.2)

    def _zoom_out(self):
        self._set_zoom(self._zoom / 1.2)

    def set_track_mute(self, track_index: int, muted: bool):
        """Update track mute state (used by export to drop muted tracks)."""
        before = self.snapshot()
        if muted:
            self._muted_tracks.add(track_index)
        else:
            self._muted_tracks.discard(track_index)
        self.track_mute_changed.emit(track_index, muted)
        self._commit("Mute track" if muted else "Unmute track", before)
        self.refresh_audio_meter()

    def set_track_solo(self, track_index: int, soloed: bool):
        """Update track solo state (other audio tracks go silent)."""
        before = self.snapshot()
        if soloed:
            self._solo_tracks.add(track_index)
        else:
            self._solo_tracks.discard(track_index)
        self.track_solo_changed.emit(track_index, soloed)
        self._commit("Solo track" if soloed else "Unsolo track", before)
        self.refresh_audio_meter()

    def set_track_lock(self, track_index: int, locked: bool):
        """Update track lock state (locked tracks reject clip changes)."""
        before = self.snapshot()
        if locked:
            self._locked_tracks.add(track_index)
        else:
            self._locked_tracks.discard(track_index)
        self.track_lock_changed.emit(track_index, locked)
        self._commit("Lock track" if locked else "Unlock track", before)

    def is_track_muted(self, track_index: int) -> bool:
        return track_index in self._muted_tracks

    def is_track_soloed(self, track_index: int) -> bool:
        return track_index in self._solo_tracks

    def is_track_locked(self, track_index: int) -> bool:
        return track_index in self._locked_tracks

    def get_muted_tracks(self) -> List[int]:
        return sorted(self._muted_tracks)

    def get_solo_tracks(self) -> List[int]:
        return sorted(self._solo_tracks)

    def is_audio_track(self, track_index: int) -> bool:
        """Return whether a track holds audio clips."""
        if 0 <= track_index < len(self._track_types):
            return self._track_types[track_index] == "audio"
        return False

    def get_transitions(self) -> List[Dict]:
        """Return all transitions for export."""
        return [dict(transition) for transition in self._transitions]

    def _sync_clip_kind(self, item: VisualClipItem) -> None:
        """Re-derive a clip's kind from its current track.

        Video tracks never carry waveforms and audio tracks never
        carry filmstrips, so crossing the boundary clears the stale
        asset and queues the right one off the GUI thread.
        """
        is_audio = self.is_audio_track(
            int(item.clip_data.get("track_index", 0))
        )
        if is_audio == item.is_audio:
            return
        item.is_audio = is_audio
        if is_audio:
            item.thumbnails = []
        else:
            item.waveform = []
        item.update()
        self._ensure_assets(item)

    def set_clip_waveform(self, item_id: str, peaks: List[float]) -> None:
        """Attach normalized waveform peaks to a clip item and repaint it."""
        item = self._find_item(item_id)
        if item is None:
            return
        if not self.is_audio_track(int(item.clip_data.get("track_index", 0))):
            return  # waveforms only belong on audio tracks
        item.waveform = list(peaks)
        item.update()
        self.refresh_audio_meter()

    # ------------------------------------------------------------------
    # Undo / Redo
    # ------------------------------------------------------------------

    def clip_count(self) -> int:
        """Return the number of clips currently on the timeline."""
        return len(self._clips)

    def track_end_ms(self, track_index: int) -> int:
        """Return the end (start + duration) of the last clip on a track.

        Returns 0 when the track holds no clips. Used to append newly
        imported media after the existing content instead of at 0, where
        it would silently collide with the first clip.
        """
        end = 0
        for item in self._clips:
            if int(item.clip_data.get("track_index", -1)) == track_index:
                start = int(item.clip_data.get("start", 0) or 0)
                duration = int(item.clip_data.get("duration", 0) or 0)
                end = max(end, start + duration)
        return end

    def snapshot(self) -> TimelineState:
        """Capture the current editable timeline state."""
        return TimelineState(
            clips=[dict(item.clip_data) for item in self._clips],
            transitions=[dict(item) for item in self._transitions],
            muted_tracks=sorted(self._muted_tracks),
            solo_tracks=sorted(self._solo_tracks),
            locked_tracks=sorted(self._locked_tracks),
            hidden_tracks=sorted(self._hidden_tracks),
            markers=[dict(marker) for marker in self._markers],
            subtitles=copy.deepcopy(self._subtitles),
            video_target=(
                -1 if self._video_target is None else int(self._video_target)
            ),
            audio_target=(
                -1 if self._audio_target is None else int(self._audio_target)
            ),
        )

    def can_undo(self) -> bool:
        return self._undo_stack.can_undo

    def can_redo(self) -> bool:
        return self._undo_stack.can_redo

    def clear_history(self) -> None:
        self._undo_stack.clear()
        self._emit_history_state()

    def apply_state(
        self,
        state: TimelineState,
        playhead_ms: Optional[int] = None,
        reset_history: bool = True,
    ) -> None:
        """Load an external timeline state (e.g. from a project file)."""
        self._restore_state(state)
        if playhead_ms is not None:
            self.set_playhead(playhead_ms)
        if reset_history:
            self.clear_history()
        self.refresh_audio_meter()

    def _emit_history_state(self) -> None:
        can_undo, can_redo = self._undo_stack.can_undo, self._undo_stack.can_redo
        self._undo_btn.setEnabled(can_undo)
        self._redo_btn.setEnabled(can_redo)
        self.undo_state_changed.emit(can_undo, can_redo)

    def _commit(self, label: str, before: TimelineState) -> bool:
        """Record a completed edit if the state actually changed."""
        if self._restoring or self._batching:
            return False
        changed = self._undo_stack.push(label, before, self.snapshot())
        self._emit_history_state()
        return changed

    def undo(self) -> bool:
        """Restore the state before the most recent edit."""
        if self._restoring:
            return False
        command = self._undo_stack.undo()
        if command is None:
            self._emit_history_state()
            return False
        try:
            self._restore_state(command.before)
        except Exception:
            logger.exception("Undo failed for %s", command.label)
            self._undo_stack.redo()
            self._emit_history_state()
            return False
        logger.info("Undo: %s", command.label)
        self._emit_history_state()
        return True

    def redo(self) -> bool:
        """Reapply the most recently undone edit."""
        if self._restoring:
            return False
        command = self._undo_stack.redo()
        if command is None:
            self._emit_history_state()
            return False
        try:
            self._restore_state(command.after)
        except Exception:
            logger.exception("Redo failed for %s", command.label)
            self._undo_stack.undo()
            self._emit_history_state()
            return False
        logger.info("Redo: %s", command.label)
        self._emit_history_state()
        return True

    def _retire_clip_item(self, item: VisualClipItem) -> None:
        """Remove a clip item now; free its C++ object next event-loop turn.

        Deleting QGraphicsItems synchronously inside event dispatch (for
        example undo triggered by a Ctrl+Z key press) aborts natively on
        Windows: Qt may still deliver the pending key/paint events of the
        current dispatch to the freed item. Keeping a Python reference
        until the next tick lets the current dispatch finish safely.
        """
        self.scene.removeItem(item)
        self._retired_items.append(item)
        if not self._retire_scheduled:
            self._retire_scheduled = True
            QTimer.singleShot(0, self._delete_retired_items)

    def _delete_retired_items(self) -> None:
        """Drop deferred references so retired clip items are freed now."""
        self._retire_scheduled = False
        self._retired_items.clear()

    def _restore_state(self, state: TimelineState) -> None:
        """Rebuild visual clips/track flags from a snapshot."""
        self._restoring = True
        try:
            for item in list(self._clips):
                self._retire_clip_item(item)
            self._clips.clear()
            self._transitions = [dict(item) for item in state.transitions]
            self._muted_tracks = set(state.muted_tracks)
            self._solo_tracks = set(state.solo_tracks)
            self._locked_tracks = set(state.locked_tracks)
            self._hidden_tracks = set(state.hidden_tracks)
            self._markers = [dict(marker) for marker in state.markers]
            self._subtitles = normalize_cues(
                copy.deepcopy(getattr(state, "subtitles", []) or [])
            )
            self._render_markers()
            for data in state.clips:
                self._create_clip_item(
                    dict(data),
                    int(data.get("track_index", 0)),
                    int(data.get("start", 0)),
                    emit=False,
                )
            self._restore_targets(state)
            self._sync_track_buttons()
            self._apply_transition_markers()
            self._refresh_visible_assets()
        finally:
            self._restoring = False
        self.subtitles_changed.emit(copy.deepcopy(self._subtitles))

    def _sync_track_buttons(self) -> None:
        for index, header in enumerate(self._track_headers):
            header.mute_btn.blockSignals(True)
            header.solo_btn.blockSignals(True)
            header.lock_btn.blockSignals(True)
            header.visibility_btn.blockSignals(True)
            target_btn = getattr(header, "target_btn", None)
            if target_btn is not None:
                target_btn.blockSignals(True)
            header.mute_btn.setChecked(index in self._muted_tracks)
            header.solo_btn.setChecked(index in self._solo_tracks)
            header.lock_btn.setChecked(index in self._locked_tracks)
            header.visibility_btn.setChecked(index not in self._hidden_tracks)
            if target_btn is not None:
                current_target = (
                    self._video_target
                    if header.track_type == "video"
                    else self._audio_target
                )
                target_btn.setChecked(current_target == index)
            header.mute_btn.blockSignals(False)
            header.solo_btn.blockSignals(False)
            header.lock_btn.blockSignals(False)
            header.visibility_btn.blockSignals(False)
            if target_btn is not None:
                target_btn.blockSignals(False)

    def _apply_transition_markers(self) -> None:
        for item in self._clips:
            item.transition_in_ms = 0
            item.transition_out_ms = 0
            item.transition_in_kind = ""
            item.transition_out_kind = ""
            item.update()
        for transition in self._transitions:
            for item in self._clips:
                clip_id = item.clip_data.get("id")
                if clip_id == transition.get("from_id"):
                    item.transition_out_ms = int(transition.get("duration_ms", 0))
                    item.transition_out_kind = str(
                        transition.get("kind", "")
                    )
                    item.update()
                if clip_id == transition.get("to_id"):
                    item.transition_in_ms = int(transition.get("duration_ms", 0))
                    item.transition_in_kind = str(
                        transition.get("kind", "")
                    )
                    item.update()

    # ------------------------------------------------------------------
    # Transitions
    # ------------------------------------------------------------------

    def add_transition(
        self,
        first_id: str,
        second_id: str,
        max_duration_ms: int = 500,
        kind: str = "crossfade",
    ) -> Optional[Dict]:
        """Create a transition between two clips on the same unlocked track."""
        if xfade_type_for(kind) is None:
            return None
        before = self.snapshot()
        data = self._create_transition(
            first_id, second_id, max_duration_ms, kind
        )
        if data is None:
            return None
        self._commit("Add transition", before)
        return data

    def set_transition(
        self,
        first_id: str,
        second_id: str,
        kind: str,
        max_duration_ms: int = 500,
    ) -> Optional[Dict]:
        """Set (or replace) the transition for a clip pair in one undo step.

        Any existing transition between the same ordered pair is replaced,
        so applying a new preset never stacks duplicates. Returns the new
        transition dict, or ``None`` when the pair/kind is not usable
        (the previous transition is then left untouched).
        """
        if xfade_type_for(kind) is None:
            return None
        try:
            duration = int(max_duration_ms)
        except (TypeError, ValueError):
            return None
        if duration <= 0:
            return None
        first = self._find_item(first_id)
        second = self._find_item(second_id)
        if first is None or second is None or first is second:
            return None
        before = self.snapshot()
        previous = list(self._transitions)
        self._transitions = [
            item
            for item in self._transitions
            if not (
                item.get("from_id") == first_id
                and item.get("to_id") == second_id
            )
        ]
        data = self._create_transition(
            first_id, second_id, duration, kind
        )
        if data is None:
            self._transitions = previous
            self._apply_transition_markers()
            return None
        self._apply_transition_markers()
        self._commit("Set transition", before)
        return data

    def transition_for_pair(
        self, first_id: str, second_id: str
    ) -> Optional[Dict]:
        """Return the stored transition for an ordered pair, if any."""
        for transition in self._transitions:
            if (
                transition.get("from_id") == first_id
                and transition.get("to_id") == second_id
            ):
                return transition
        return None

    def transition_pair_for_selection(self):
        """Return ``(from_id, to_id)`` for the selected clip's junction.

        The partner is the next clip on the same track (by start time);
        when the selected clip is the last one, the previous clip is the
        source and the selected clip is the target. ``None`` without a
        selection or a same-track neighbour.
        """
        selected = [
            item
            for item in self.scene.selectedItems()
            if isinstance(item, VisualClipItem)
        ]
        if not selected:
            return None
        first = min(
            selected, key=lambda i: int(i.clip_data.get("start", 0))
        )
        track = int(first.clip_data.get("track_index", 0))
        start = int(first.clip_data.get("start", 0))
        same_track = [
            item
            for item in self._clips
            if item is not first
            and int(item.clip_data.get("track_index", 0)) == track
        ]
        following = [
            item
            for item in same_track
            if int(item.clip_data.get("start", 0)) >= start
        ]
        if following:
            second = min(
                following, key=lambda i: int(i.clip_data.get("start", 0))
            )
            return (
                str(first.clip_data.get("id")),
                str(second.clip_data.get("id")),
            )
        preceding = [
            item
            for item in same_track
            if int(item.clip_data.get("start", 0)) < start
        ]
        if preceding:
            source = max(
                preceding, key=lambda i: int(i.clip_data.get("start", 0))
            )
            return (
                str(source.clip_data.get("id")),
                str(first.clip_data.get("id")),
            )
        return None

    def _create_transition(
        self,
        first_id: str,
        second_id: str,
        max_duration_ms: int = 500,
        kind: str = "crossfade",
    ) -> Optional[Dict]:
        """Create a transition without snapshot/commit (caller owns undo)."""
        first = self._find_item(first_id)
        second = self._find_item(second_id)
        if first is None or second is None or first is second:
            return None
        track = int(first.clip_data.get("track_index", 0))
        if track != int(second.clip_data.get("track_index", 0)):
            return None
        if self.is_track_locked(track) or self.is_track_muted(track):
            return None

        # GUI edits (move/trim/add) reject overlaps, so two clips can only
        # ever be adjacent -- yet a transition needs an overlap to blend.
        # Create it here: shift the second clip left over the first clip's
        # tail by the transition duration (still one undoable commit,
        # because ``before`` was captured above).
        f_start = int(first.clip_data.get("start", 0))
        f_end = f_start + int(first.clip_data.get("duration", 0))
        s_start = int(second.clip_data.get("start", 0))
        s_end = s_start + int(second.clip_data.get("duration", 0))
        if s_start >= f_end:
            gap = s_start - f_end
            target_overlap = min(
                max_duration_ms,
                int(first.clip_data.get("duration", 0)),
                int(second.clip_data.get("duration", 0)),
            )
            new_start = s_start - (gap + target_overlap)
            if new_start < 0:
                new_start = 0
            # Do not crash into an earlier clip on the same track.
            for other in self._item_data():
                if str(other.get("id")) in (
                    str(first.clip_data.get("id")),
                    str(second.clip_data.get("id")),
                ):
                    continue
                if int(other.get("track_index", -1)) != track:
                    continue
                o_start = int(other.get("start", 0))
                o_end = o_start + int(other.get("duration", 0))
                if new_start < o_end and o_start < s_end and o_end > new_start:
                    new_start = max(new_start, o_end)
            if f_end - new_start <= 0:
                return None
            if new_start != s_start:
                second.clip_data["start"] = new_start
                self._replace_item_data(second.clip_data.get("id"), second.clip_data)

        transition = make_transition(
            first.clip_data, second.clip_data, max_duration_ms, kind
        )
        if transition is None:
            return None
        data = transition.to_dict()
        self._transitions.append(data)
        first.transition_out_ms = transition.duration_ms
        first.transition_out_kind = transition.kind
        second.transition_in_ms = transition.duration_ms
        second.transition_in_kind = transition.kind
        first.update()
        second.update()
        self.transition_added.emit(data)
        return data

    def remove_transition(self, first_id: str, second_id: str) -> Optional[Dict]:
        """Remove a transition between two clips."""
        before = self.snapshot()
        remaining: List[Dict] = []
        removed: Optional[Dict] = None
        for transition in self._transitions:
            if (
                transition.get("from_id") == first_id
                and transition.get("to_id") == second_id
            ):
                removed = transition
            else:
                remaining.append(transition)
        if removed is None:
            return None
        self._transitions = remaining
        self._apply_transition_markers()
        self.transition_removed.emit(removed)
        self._commit("Remove transition", before)
        return removed

    def remove_clip(self, item_id: str, ripple: bool = False) -> bool:
        """Delete a clip, optionally shifting later clips left (ripple delete)."""
        item = self._find_item(item_id)
        if item is None:
            return False
        track = int(item.clip_data.get("track_index", 0))
        if self.is_track_locked(track):
            return False
        before = self.snapshot()
        # Same-track ripple plan computed before removal (Premiere
        # ripple delete closes the gap on the clip's own track only;
        # clips on locked tracks never move).
        shifts: List[Tuple[str, int]] = []
        if ripple:
            locked_ids = {
                str(other.clip_data.get("id"))
                for other in self._clips
                if self.is_track_locked(
                    int(other.clip_data.get("track_index", 0))
                )
            }
            _target, shifts = ripple_delete_plan(
                self._item_data(), item_id, locked_ids
            )

        self._retire_clip_item(item)
        self._clips.remove(item)
        self._transitions = [
            t
            for t in self._transitions
            if item_id not in (t.get("from_id"), t.get("to_id"))
        ]
        for cid, new_start in shifts:
            shifted = self._find_item(cid)
            if shifted is None:
                continue
            strack = int(shifted.clip_data.get("track_index", 0))
            if self.is_track_locked(strack):
                continue
            shifted.clip_data["start"] = new_start
            shifted.setPos(
                new_start * self._scale(),
                clip_scene_y(strack, self._track_height, LANE_TOP_OFFSET),
            )
            self.clip_moved.emit(shifted.clip_data, strack, new_start)
        self._apply_transition_markers()
        self.clip_removed.emit(item_id)
        self._commit("Ripple delete clip" if ripple else "Delete clip", before)
        return True

    # ------------------------------------------------------------------
    # Keyboard-driven edit actions
    # ------------------------------------------------------------------

    def selected_clip_ids(self) -> List[str]:
        """Return ids of currently selected clip items."""
        return [
            str(item.clip_data.get("id"))
            for item in self.scene.selectedItems()
            if isinstance(item, VisualClipItem) and item.clip_data.get("id")
        ]

    def notify_clip_selected(self) -> None:
        """Publish the first selected clip for the Properties panel."""
        ids = self.selected_clip_ids()
        if not ids:
            return
        item = self._find_item(ids[0])
        if item is not None:
            self.clip_selected.emit(dict(item.clip_data))

    def update_clip(self, item_id: str, updates: Dict) -> bool:
        """Apply Properties-panel edits to a clip and re-draw it."""
        item = self._find_item(item_id)
        if item is None:
            return False
        track = int(item.clip_data.get("track_index", 0))
        if self.is_track_locked(track):
            return False
        before = self.snapshot()
        in_point = int(updates.get("in_point_ms", item.clip_data.get("in_point_ms", 0)))
        out_point = int(
            updates.get(
                "out_point_ms",
                item.clip_data.get("out_point_ms", item.clip_data.get("duration", 0)),
            )
        )
        speed = float(updates.get("speed", item.clip_data.get("speed", 1.0)))
        out_point = max(in_point, out_point)
        speed = max(0.25, min(4.0, speed))
        duration = max(1, int((out_point - in_point) / speed))
        merged = {
            "in_point_ms": in_point,
            "out_point_ms": out_point,
            "speed": speed,
            "duration": duration,
        }
        if "smooth_slowmo" in updates:
            _smooth = updates["smooth_slowmo"]
            if isinstance(_smooth, str):
                merged["smooth_slowmo"] = _smooth.strip().lower() in (
                    "1",
                    "true",
                    "yes",
                    "on",
                )
            else:
                merged["smooth_slowmo"] = bool(_smooth)
        # Phase 4 Effect Controls keys: replaced wholesale with fresh
        # normalized copies (never mutated in place), which keeps
        # shallow snapshot copies safe for undo.
        if "opacity" in updates:
            merged["opacity"] = max(
                0.0, min(1.0, float(updates["opacity"]))
            )
        if "fade_in_ms" in updates:
            merged["fade_in_ms"] = max(0, int(updates["fade_in_ms"]))
        if "fade_out_ms" in updates:
            merged["fade_out_ms"] = max(0, int(updates["fade_out_ms"]))
        if "chroma" in updates:
            merged["chroma"] = normalize_chroma(updates["chroma"]).to_dict()
        if "text_style" in updates:
            value = updates["text_style"]
            merged["text_style"] = (
                style_from_dict(value).to_dict()
                if isinstance(value, dict)
                else None
            )
        if "grade" in updates:
            value = updates["grade"]
            merged["grade"] = (
                normalize_grade(value).to_dict()
                if isinstance(value, dict)
                else None
            )
        if "volume" in updates:
            merged["volume"] = max(0.0, float(updates["volume"]))
        # Phase W3 audio enhancement keys (clamped; undo via _commit).
        for _bool_key in ("denoise_enabled", "duck_under_dialogue"):
            if _bool_key in updates:
                _v = updates[_bool_key]
                if isinstance(_v, str):
                    merged[_bool_key] = _v.strip().lower() in (
                        "1",
                        "true",
                        "yes",
                        "on",
                    )
                else:
                    merged[_bool_key] = bool(_v)
        if "denoise_strength" in updates:
            try:
                merged["denoise_strength"] = max(
                    0.0, min(100.0, float(updates["denoise_strength"]))
                )
            except (TypeError, ValueError):
                pass
        for _eq_key in ("eq_bass_db", "eq_mid_db", "eq_treble_db"):
            if _eq_key in updates:
                try:
                    merged[_eq_key] = max(
                        -12.0, min(12.0, float(updates[_eq_key]))
                    )
                except (TypeError, ValueError):
                    pass
        if "duck_amount_db" in updates:
            try:
                merged["duck_amount_db"] = max(
                    -24.0, min(0.0, float(updates["duck_amount_db"]))
                )
            except (TypeError, ValueError):
                pass
        # Motion/Transform keys (Effect Controls Motion group).
        if "scale" in updates:
            merged["scale"] = max(0.1, min(4.0, float(updates["scale"])))
        if "pos_x" in updates:
            merged["pos_x"] = int(updates["pos_x"])
        if "pos_y" in updates:
            merged["pos_y"] = int(updates["pos_y"])
        if "rotation" in updates:
            merged["rotation"] = max(
                -360.0, min(360.0, float(updates["rotation"]))
            )
        if "keyframes" in updates:
            try:
                _tracks = keyframes_from_data(updates.get("keyframes") or {})
            except Exception:
                _tracks = {}
            _kf = keyframes_to_data(_tracks)
            _clean: Dict[str, List[Dict]] = {}
            for _param, _entries in _kf.items():
                _kept: List[Dict] = []
                for _entry in _entries:
                    try:
                        _value = _entry.get("value")
                        _time = int(_entry.get("time_ms", 0) or 0)
                        if _param == "scale":
                            _value = max(0.1, min(4.0, float(_value)))
                        elif _param == "opacity":
                            _value = max(0.0, min(1.0, float(_value)))
                        elif _param in ("pos_x", "pos_y"):
                            _value = int(_value)
                        else:
                            continue
                    except (TypeError, ValueError):
                        continue
                    if _time >= 0:
                        _kept.append(
                            {
                                "time_ms": _time,
                                "value": _value,
                                "interpolation": str(
                                    _entry.get("interpolation", "linear")
                                ),
                            }
                        )
                if _kept:
                    _clean[_param] = _kept
            if _clean:
                merged["keyframes"] = _clean
            else:
                item.clip_data.pop("keyframes", None)
        item.clip_data.update(merged)
        item._update_geometry()
        item.update()
        self.clip_trimmed.emit(item.clip_data, in_point, out_point)
        self._commit("Edit clip properties", before)
        return True

    def set_subtitles(self, cues, commit: bool = True) -> None:
        """Replace all caption cues (normalized/sorted); undoable."""
        before = self.snapshot() if commit else None
        self._subtitles = normalize_cues(cues)
        if commit:
            self._commit("Edit subtitles", before)
        self.subtitles_changed.emit(copy.deepcopy(self._subtitles))

    def get_subtitles(self) -> List[Dict]:
        return copy.deepcopy(self._subtitles)

    def add_subtitle_cue(self, cue) -> bool:
        normalized = normalize_cue_dict(cue)
        if normalized is None:
            return False
        before = self.snapshot()
        self._subtitles = normalize_cues([*self._subtitles, normalized])
        self._commit("Add subtitle", before)
        self.subtitles_changed.emit(copy.deepcopy(self._subtitles))
        return True

    def update_subtitle_cue(self, index: int, updates) -> bool:
        if not 0 <= index < len(self._subtitles):
            return False
        merged = copy.deepcopy(self._subtitles[index])
        updates = dict(updates or {})
        if isinstance(updates.get("style"), dict):
            style = dict(merged.get("style") or {})
            style.update(updates.pop("style"))
            merged["style"] = style
        merged.update(updates)
        normalized = normalize_cue_dict(merged)
        if normalized is None:
            return False
        before = self.snapshot()
        self._subtitles[index] = normalized
        self._subtitles = normalize_cues(self._subtitles)
        self._commit("Edit subtitle", before)
        self.subtitles_changed.emit(copy.deepcopy(self._subtitles))
        return True

    def delete_subtitle_cue(self, index: int) -> bool:
        if not 0 <= index < len(self._subtitles):
            return False
        before = self.snapshot()
        del self._subtitles[index]
        self._commit("Delete subtitle", before)
        self.subtitles_changed.emit(copy.deepcopy(self._subtitles))
        return True

    def subtitle_at(self, position_ms: int) -> Optional[Dict]:
        for cue in self._subtitles:
            if int(cue.get("start_ms", 0)) <= position_ms < int(
                cue.get("end_ms", 0)
            ):
                return copy.deepcopy(cue)
        return None

    def _clip_id_at_playhead(self) -> Optional[str]:
        """Return the first clip spanning the playhead, if any."""
        position = self.get_playhead()
        for item in sorted(
            self._clips, key=lambda i: int(i.clip_data.get("start", 0))
        ):
            start = int(item.clip_data.get("start", 0))
            end = start + int(item.clip_data.get("duration", 0))
            if start <= position <= end:
                return str(item.clip_data.get("id"))
        return None

    def split_at_playhead(self) -> bool:
        """Razor the selected clip (or the clip under the playhead)."""
        ids = self.selected_clip_ids()
        item_id = ids[0] if ids else self._clip_id_at_playhead()
        if item_id is None:
            return False
        item = self._find_item(item_id)
        if item is None or self.is_track_locked(
            int(item.clip_data.get("track_index", 0))
        ):
            return False
        before = self.snapshot()
        self.razor_clip(item_id, self.get_playhead())
        return self.snapshot() != before

    def delete_selected(self, ripple: bool = False) -> bool:
        """Delete selected clips, optionally rippling later clips on their tracks."""
        ids = self.selected_clip_ids()
        if not ids:
            return False
        deletable: List[str] = []
        for item_id in ids:
            item = self._find_item(item_id)
            if item is None:
                continue
            if self.is_track_locked(
                int(item.clip_data.get("track_index", 0))
            ):
                continue
            deletable.append(item_id)
        if not deletable:
            return False
        before = self.snapshot()
        self._batching = True
        try:
            for item_id in deletable:
                self.remove_clip(item_id, ripple=ripple)
        finally:
            self._batching = False
        return self._commit(
            "Ripple delete clips" if ripple else "Delete clips", before
        )

    def add_transition_from_selection(
        self, max_duration_ms: int = 500, kind: str = "crossfade"
    ) -> None:
        """Crossfade the selected clip with the next clip on its track."""
        selected = self.scene.selectedItems()
        selected = [i for i in selected if isinstance(i, VisualClipItem)]
        if not selected:
            return
        first = selected[0]
        track = int(first.clip_data.get("track_index", 0))
        candidates = [
            item
            for item in self._clips
            if item is not first
            and int(item.clip_data.get("track_index", 0)) == track
            and int(item.clip_data.get("start", 0))
            >= int(first.clip_data.get("start", 0))
        ]
        if not candidates:
            return
        second = min(candidates, key=lambda i: int(i.clip_data.get("start", 0)))
        self.add_transition(
            first.clip_data.get("id"),
            second.clip_data.get("id"),
            max_duration_ms,
            kind,
        )

    # ------------------------------------------------------------------
    # Playhead (monitor synchronisation)
    # ------------------------------------------------------------------

    def timeline_end_ms(self) -> int:
        """End of the timeline content in ms (0 when empty)."""
        end = 0
        for item in self._clips:
            data = item.clip_data
            end = max(
                end,
                int(data.get("start", 0)) + int(data.get("duration", 0)),
            )
        return end

    def set_playhead(self, position_ms: int, emit: bool = False) -> None:
        """Move the playhead to the nearest frame of the project frame rate.

        Invalid positions (non-numeric, negative, NaN/inf) are rejected
        and the playhead stays where it is. Finite positions beyond the
        timeline end are clamped to the end (0 on an empty timeline), so
        a wild scrub/scroll gesture can never send the playhead — and
        with it the view — to astronomical positions. While a scrub drag
        is active the view is not scrolled: scrolling mid-drag shifts
        the scene coordinates under the cursor and feeds back into
        ever-larger positions.
        """
        try:
            value = float(position_ms)
        except (TypeError, ValueError):
            logger.warning("Ignoring invalid playhead position %r", position_ms)
            return
        if not math.isfinite(value) or value < 0:
            logger.warning("Ignoring invalid playhead position %r", position_ms)
            return
        end = self.timeline_end_ms()
        clamped = min(value, float(end))
        self._playhead_ms = min(quantize_to_frame(clamped, self._fps), end)
        self.playhead.setPos(self._playhead_ms * self._scale(), 0)
        self.timecode_lbl.setText(format_timecode(self._playhead_ms, self._fps))
        if not self.view._scrubbing:
            self.scroll_to_ms(self._playhead_ms)
        self.refresh_audio_meter()
        if emit:
            self.playhead_moved.emit(self._playhead_ms)

    def get_playhead(self) -> int:
        """Return the current playhead position in milliseconds."""
        return self._playhead_ms

    def view_state(self) -> Dict[str, float]:
        """Return zoom/scroll state for project persistence."""
        bar = self.view.horizontalScrollBar()
        return {
            "zoom": float(self._zoom),
            "scroll_x": float(bar.value() if bar else 0),
            "track_height": int(self._track_height),
        }

    def apply_view_state(self, state: Optional[Dict[str, Any]]) -> None:
        """Restore saved zoom/scroll state (tolerating incomplete data)."""
        if not state:
            return
        try:
            zoom = max(MIN_ZOOM, min(MAX_ZOOM, float(state.get("zoom", self._zoom))))
            self._zoom = zoom
            self._set_zoom(zoom)
            height = int(float(state.get("track_height", self._track_height)))
            if height != self._track_height:
                self._track_height_spin.blockSignals(True)
                self.set_track_height(height)
                self._track_height_spin.setValue(height)
                self._track_height_spin.blockSignals(False)
            bar = self.view.horizontalScrollBar()
            if bar is not None:
                bar.setValue(max(0, int(float(state.get("scroll_x", 0)))))
        except (TypeError, ValueError):
            logger.warning("Ignoring invalid saved timeline view state")

    # ------------------------------------------------------------------
    # Clip creation, drag, trim and razor
    # ------------------------------------------------------------------

    def _unique_clip_id(self, base: str) -> str:
        used = {item.clip_data.get("id") for item in self._clips}
        candidate = base
        while candidate in used:
            self._razor_seq += 1
            candidate = f"{base}_r{self._razor_seq}"
        return candidate

    def _create_clip_item(
        self, data: Dict, track_index: int, position_ms: int, emit: bool = True
    ) -> VisualClipItem:
        """Create and place a visual clip (also used when restoring history)."""
        item = VisualClipItem(data, self)
        item.ms_to_px = self._scale()
        item.is_audio = self.is_audio_track(track_index)
        item.setPos(
            position_ms * item.ms_to_px,
            clip_scene_y(track_index, self._track_height, LANE_TOP_OFFSET),
        )
        self.scene.addItem(item)
        self._clips.append(item)
        if emit:
            self.clip_added.emit(data, track_index, position_ms)
        return item

    def add_clip_to_timeline(self, clip_data: Dict, track_index: int, position_ms: int):
        """Add a visual clip to the canvas, rejecting overlaps/locked tracks."""
        before = self.snapshot()
        if self.is_track_locked(track_index):
            return None
        data = dict(clip_data)
        data["start"] = position_ms
        data["track_index"] = track_index
        duration = int(data.get("duration", 1000))
        if overlapping_clip(
            self._item_data(),
            position_ms,
            position_ms + duration,
            track_index=track_index,
        ) is not None:
            return None

        item = self._create_clip_item(data, track_index, position_ms)
        self._ensure_assets(item)
        self._commit("Add clip", before)
        return item

    def append_clips_sequentially(self, entries, label: str = "Add clips to timeline") -> int:
        """Append ``(clip_data, track_index)`` pairs end-to-end (ONE undo).

        Each track's cursor starts at ``track_end_ms(track)`` and
        advances by each added clip's duration, so a batch lands
        sequentially after whatever is already on the track.
        Returns the number of timeline clips added.
        """
        entries = list(entries or [])
        if not entries:
            return 0
        before = self.snapshot()
        cursors: dict[int, int] = {}
        added = 0
        self._batching = True
        try:
            for data, track_index in entries:
                track_index = int(track_index)
                cursor = cursors.setdefault(track_index, self.track_end_ms(track_index))
                item = self.add_clip_to_timeline(dict(data), track_index, cursor)
                if item is not None:
                    added += 1
                    cursors[track_index] = cursor + int(data.get("duration", 0) or 0)
        finally:
            self._batching = False
        if added:
            self._commit(label, before)
        return added

    def insert_clips_at_playhead(
        self, entries, at_ms: int, label: str = "Insert at playhead"
    ) -> int:
        """Insert ``(clip_data, track_index)`` pairs at ``at_ms`` (ONE undo).

        Clips spanning the insert point on affected tracks are split
        first; later clips on those tracks shift right by the total
        inserted duration per track so the new clips land exactly at
        the playhead. Locked tracks are left untouched (their entries
        are skipped). Returns the number of timeline clips added.
        """
        entries = [
            (dict(data), int(track)) for data, track in (entries or [])
        ]
        if not entries:
            return 0
        at_ms = quantize_to_frame(int(at_ms), self._fps)
        before = self.snapshot()
        self._batching = True
        added = 0
        try:
            totals: Dict[int, int] = {}
            for data, track in entries:
                totals[track] = totals.get(track, 0) + int(
                    data.get("duration", 0) or 0
                )
            for track, total in totals.items():
                if total <= 0 or self.is_track_locked(track):
                    continue
                # Split any clip spanning the insert point on this track.
                for item in list(self._clips):
                    if int(item.clip_data.get("track_index", 0)) != track:
                        continue
                    start = int(item.clip_data.get("start", 0))
                    end = start + int(item.clip_data.get("duration", 0))
                    if start < at_ms < end:
                        self.razor_clip(
                            str(item.clip_data.get("id")), at_ms
                        )
                # Shift downstream clips right by the inserted total.
                for item in list(self._clips):
                    if int(item.clip_data.get("track_index", 0)) != track:
                        continue
                    start = int(item.clip_data.get("start", 0))
                    if start >= at_ms:
                        new_start = start + total
                        item.clip_data["start"] = new_start
                        item.setPos(
                            new_start * self._scale(),
                            clip_scene_y(
                                track, self._track_height, LANE_TOP_OFFSET
                            ),
                        )
                        self.clip_moved.emit(item.clip_data, track, new_start)
            cursors: Dict[int, int] = {}
            for data, track in entries:
                cursor = cursors.setdefault(track, at_ms)
                item = self.add_clip_to_timeline(dict(data), track, cursor)
                if item is not None:
                    added += 1
                    cursors[track] = cursor + int(data.get("duration", 0) or 0)
        finally:
            self._batching = False
        if added:
            self._commit(label, before)
        return added

    def apply_item_drag(self, item: VisualClipItem, delta: QPointF) -> None:
        """Preview a live move/trim using the pure edit helpers."""
        drag = item._drag
        if drag is None:
            return
        scale = self._scale()
        if scale <= 0:
            return
        cid = item.clip_data.get("id")
        start, duration, track = drag["start"], drag["duration"], drag["track"]
        snap_points = self._snap_points(cid) if self.is_snap_enabled() else []
        threshold = self._snap_threshold_ms() if self.is_snap_enabled() else 0
        delta_ms = int(delta.x() / scale)

        if drag["mode"] == "move":
            target_track = track_from_y(
                drag["y"] + delta.y(),
                len(self._track_headers),
                top_offset=LANE_TOP_OFFSET,
            )
            if self.is_track_locked(target_track):
                return
            result = resolve_move(
                start + delta_ms,
                duration,
                target_track,
                self._item_data(cid),
                snap_points,
                threshold,
                ignore_id=cid,
            )
            if result is None:
                return
            result = quantize_to_frame(result, self._fps)
            item._preview = ("move", result, duration, target_track)
            item.setPos(
                result * scale,
                clip_scene_y(target_track, self._track_height, LANE_TOP_OFFSET),
            )
            return

        edge = "start" if drag["mode"] == "trim_start" else "end"
        result = resolve_trim(
            start,
            duration,
            edge,
            delta_ms,
            track,
            self._item_data(cid),
            snap_points,
            threshold,
            ignore_id=cid,
        )
        if result is None:
            return
        new_start, new_duration = result
        new_start = quantize_to_frame(new_start, self._fps)
        end = quantize_to_frame(new_start + new_duration, self._fps)
        new_duration = max(self.frame_ms, end - new_start)
        original = dict(item.clip_data)
        original["start"] = start
        original["duration"] = duration
        applied = (
            new_start - start if edge == "start" else new_duration - duration
        )
        trimmed = trim_clip(original, edge, applied, self._fps)
        new_start = trimmed["start"]
        new_duration = trimmed["duration"]
        item._preview = (
            drag["mode"],
            new_start,
            new_duration,
            track,
            trimmed["in_point_ms"],
            trimmed["out_point_ms"],
        )
        item.clip_data["start"] = new_start
        item.clip_data["duration"] = new_duration
        item.ms_to_px = scale
        item._update_geometry()
        item.setPos(
            new_start * scale,
            clip_scene_y(track, self._track_height, LANE_TOP_OFFSET),
        )
        item.update()

    def commit_item_drag(self, item: VisualClipItem) -> None:
        """Commit the final drag preview and emit the matching signal."""
        preview = item._preview
        drag = item._drag
        if preview is None or drag is None:
            return
        mode, start, duration, track = preview[:4]
        cid = item.clip_data.get("id")
        item.clip_data["start"] = start
        item.clip_data["duration"] = duration
        item.clip_data["track_index"] = track
        self._sync_clip_kind(item)
        if len(preview) > 4:
            item.clip_data["in_point_ms"] = preview[4]
            item.clip_data["out_point_ms"] = preview[5]

        if mode == "move":
            self.clip_moved.emit(item.clip_data, track, start)
            self._commit(
                "Move clip", getattr(item, "_undo_before", self.snapshot())
            )
            return

        self.clip_trimmed.emit(item.clip_data, start, start + duration)
        if self.is_ripple_enabled():
            shift = (start + duration) - drag["old_end"]
            self._apply_ripple(drag["old_end"], shift, (cid,))
        self._commit(
            "Move clip" if mode == "move" else "Trim clip",
            getattr(item, "_undo_before", self.snapshot()),
        )

    def set_clip_title(self, item: VisualClipItem, text: str) -> bool:
        """Set (or clear, when empty) a clip's per-clip title text (C2).

        The text is stored in both ``text_overlay`` and a plain
        ``text_style`` dict so the sequence renderer and the preview
        engine (which already honour per-clip text) pick it up; a clip
        title takes precedence over the global export text for that
        clip, and clips without a title keep the global text.
        """
        before = self.snapshot()
        clean = (text or "").strip()
        if clean:
            item.clip_data["text_overlay"] = clean
            item.clip_data["text_style"] = {"text": clean}
        else:
            item.clip_data["text_overlay"] = None
            item.clip_data["text_style"] = None
        item.update()
        self.clip_title_changed.emit(item.clip_data)
        return self._commit("Set clip title", before)

    def edit_clip_title(self, item: VisualClipItem) -> None:
        """Ask for a clip title via dialog, then apply it."""
        current = item._title_text()
        name, accepted = QInputDialog.getText(
            self, "Clip Title", "Title shown on this clip:", text=current
        )
        if accepted:
            self.set_clip_title(item, name)

    def _selected_items(self) -> List[VisualClipItem]:
        return [
            item
            for item in self._clips
            if item.isSelected() and not self.is_track_locked(
                int(item.clip_data.get("track_index", 0))
            )
        ]

    def _replace_item_data(self, item_id: str, data: Dict) -> bool:
        item = self._find_item(item_id)
        if item is None:
            return False
        item.clip_data = data
        self._sync_clip_kind(item)
        item.ms_to_px = self._scale()
        item._update_geometry()
        item.setPos(
            int(data.get("start", 0)) * item.ms_to_px,
            clip_scene_y(
                int(data.get("track_index", 0)),
                self._track_height,
                LANE_TOP_OFFSET,
            ),
        )
        item.update()
        return True

    def copy_selected(self) -> int:
        """Copy selected clips to the internal clipboard."""
        self._clipboard = [
            dict(item.clip_data) for item in self._selected_items()
        ]
        return len(self._clipboard)

    def paste_clips(self) -> bool:
        """Paste copied clips at the playhead on their original tracks."""
        if not self._clipboard:
            return False
        before = self.snapshot()
        used = {str(data.get("id", "")) for data in self._item_data()}
        cursor = self.get_playhead()
        for data in self._clipboard:
            clip = dict(data)
            base = f"{clip.get('id', 'clip')}_paste"
            new_id = base
            counter = 1
            while new_id in used:
                new_id = f"{base}_{counter}"
                counter += 1
            used.add(new_id)
            clip["id"] = new_id
            clip["start"] = cursor
            track = int(clip.get("track_index", 0))
            # Phase 3: pasted clips land on the active source patch
            # target for their type when one is set (Premiere-style).
            if 0 <= track < len(self._track_types):
                track_type = self._track_types[track]
                target = (
                    self._video_target
                    if track_type == "video"
                    else self._audio_target
                )
                if target is not None and target != track:
                    track = int(target)
                    clip["track_index"] = track
            duration = int(clip.get("duration", 0))
            if self.is_track_locked(track) or overlapping_clip(
                self._item_data(),
                cursor,
                cursor + duration,
                track_index=track,
            ):
                cursor += duration
                continue
            self._create_clip_item(clip, track, cursor)
            cursor += int(clip.get("duration", 0))
        self._commit("Paste clips", before)
        return True

    def duplicate_selected(self) -> bool:
        """Duplicate selected clips immediately after their originals."""
        items = self._selected_items()
        if not items:
            return False
        before = self.snapshot()
        ids = [item.clip_data.get("id") for item in items]
        for clip in duplicate_clips(self._item_data(), ids):
            track = int(clip.get("track_index", 0))
            start = int(clip.get("start", 0))
            duration = int(clip.get("duration", 0))
            if self.is_track_locked(track) or overlapping_clip(
                self._item_data(),
                start,
                start + duration,
                track_index=track,
            ):
                continue
            self._create_clip_item(clip, track, start)
        self._commit("Duplicate clips", before)
        return True

    def roll_selected(self, delta_frames: int) -> bool:
        """Roll the boundary between the selected clip and its next neighbour."""
        items = self._selected_items()
        if len(items) != 1:
            return False
        item = items[0]
        first = dict(item.clip_data)
        track = int(first.get("track_index", 0))
        neighbours = sorted(
            (
                data
                for data in self._item_data(first.get("id"))
                if int(data.get("track_index", 0)) == track
            ),
            key=lambda data: int(data.get("start", 0)),
        )
        second = next(
            (
                data
                for data in neighbours
                if int(data.get("start", 0))
                >= int(first.get("start", 0)) + int(first.get("duration", 0))
            ),
            None,
        )
        if second is None:
            return False
        rolled = roll_edit(
            first, second, delta_frames * self.frame_ms, self._fps
        )
        if rolled is None:
            return False
        before = self.snapshot()
        self._replace_item_data(first["id"], rolled[0])
        self._replace_item_data(second["id"], rolled[1])
        self._commit("Roll edit", before)
        return True

    def slip_selected(self, delta_frames: int) -> bool:
        """Shift source in/out points without moving the clip on the timeline."""
        items = self._selected_items()
        if len(items) != 1:
            return False
        before = self.snapshot()
        item = items[0]
        updated = slip_edit(
            dict(item.clip_data), delta_frames * self.frame_ms, self._fps
        )
        self._replace_item_data(item.clip_data["id"], updated)
        self._commit("Slip edit", before)
        return True

    def slide_selected(self, delta_frames: int) -> bool:
        """Move a clip and ripple same-track neighbours to keep them adjacent."""
        items = self._selected_items()
        if len(items) != 1:
            return False
        before = self.snapshot()
        item = items[0]
        moved, shifts = slide_edit(
            dict(item.clip_data),
            self._item_data(item.clip_data.get("id")),
            delta_frames * self.frame_ms,
            self._fps,
        )
        self._replace_item_data(moved["id"], moved)
        for cid, new_start in shifts:
            peer = self._find_item(cid)
            if peer is None or self.is_track_locked(
                int(peer.clip_data.get("track_index", 0))
            ):
                continue
            track = int(peer.clip_data.get("track_index", 0))
            peer.clip_data["start"] = new_start
            peer.setPos(
                new_start * self._scale(),
                clip_scene_y(track, self._track_height, LANE_TOP_OFFSET),
            )
        self._commit("Slide edit", before)
        return True

    def add_track(self, track_type: str = "video") -> int:
        """Append a track and return its index."""
        before = self.snapshot()
        index = len(self._track_headers)
        self._add_track_header(f"{'A' if track_type == 'audio' else 'V'}{index + 1}", track_type)
        self._commit("Add track", before)
        self.track_visibility_changed.emit(index, True)
        return index

    def remove_track(self, index: int) -> bool:
        """Remove an empty, unlocked track; never silently removes clips."""
        if not 0 <= index < len(self._track_headers) or len(self._track_headers) <= 1:
            return False
        if any(
            int(data.get("track_index", 0)) == index
            for data in self._item_data()
        ):
            return False
        before = self.snapshot()
        header = self._track_headers.pop(index)
        self.headers_vbox.removeWidget(header)
        header.deleteLater()
        self._track_types.pop(index)
        for data in self._item_data():
            current = int(data.get("track_index", 0))
            if current > index:
                self._replace_item_data(
                    data["id"], {**data, "track_index": current - 1}
                )
        for group in (self._muted_tracks, self._solo_tracks, self._locked_tracks, self._hidden_tracks):
            shifted = [value - 1 for value in group if value > index]
            group.discard(index)
            group.update(shifted)
        self._commit("Remove track", before)
        return True

    def rename_track(self, index: int, name: str) -> bool:
        if not 0 <= index < len(self._track_headers) or not str(name).strip():
            return False
        before = self.snapshot()
        self._track_headers[index].set_name(str(name).strip())
        self._commit("Rename track", before)
        return True

    def rename_track_dialog(self) -> bool:
        selected = self._selected_items()
        index = (
            int(selected[0].clip_data.get("track_index", 0))
            if selected
            else max(0, len(self._track_headers) - 1)
        )
        if not 0 <= index < len(self._track_headers):
            return False
        current = self._track_headers[index].name_label.text()
        name, accepted = QInputDialog.getText(
            self, "Rename Track", "Track name:", text=current
        )
        return bool(accepted and self.rename_track(index, str(name)))

    def set_track_height(self, height: int) -> None:
        """Apply a uniform track height to headers and clips."""
        self._track_height = max(40, int(height))
        for header in self._track_headers:
            header.set_height(self._track_height)
        self._set_zoom(self._zoom)

    def add_marker(self, position_ms: Optional[int] = None, label: Optional[str] = None) -> bool:
        """Add a frame-accurate marker at the playhead."""
        before = self.snapshot()
        time_ms = quantize_to_frame(
            self.get_playhead() if position_ms is None else position_ms,
            self._fps,
        )
        if any(int(marker["time_ms"]) == time_ms for marker in self._markers):
            return False
        name = str(label or f"Marker {len(self._markers) + 1}")
        self._markers.append(
            {
                "time_ms": time_ms,
                "label": name,
                "duration_ms": 0,
                "color": active_palette()["panel-header-fg"],
                "notes": "",
            }
        )
        self._markers.sort(key=lambda marker: marker["time_ms"])
        self._render_markers()
        return self._commit("Add marker", before)

    def rename_marker(self, time_ms: int, label: str) -> bool:
        marker = next(
            (item for item in self._markers if int(item["time_ms"]) == time_ms),
            None,
        )
        if marker is None or not str(label).strip():
            return False
        before = self.snapshot()
        marker["label"] = str(label).strip()
        self._render_markers()
        return self._commit("Rename marker", before)

    def delete_marker(self, time_ms: int) -> bool:
        before = self.snapshot()
        remaining = [
            marker
            for marker in self._markers
            if int(marker["time_ms"]) != time_ms
        ]
        if len(remaining) == len(self._markers):
            return False
        self._markers = remaining
        self._render_markers()
        return self._commit("Delete marker", before)

    def rename_marker_dialog(self) -> bool:
        time_ms = quantize_to_frame(self.get_playhead(), self._fps)
        marker = next(
            (item for item in self._markers if int(item["time_ms"]) == time_ms),
            None,
        )
        if marker is None:
            nearest = min(
                self._markers,
                key=lambda item: abs(int(item["time_ms"]) - self.get_playhead()),
                default=None,
            )
            if nearest is None:
                return False
            time_ms = int(nearest["time_ms"])
            marker = nearest
        label, accepted = QInputDialog.getText(
            self, "Rename Marker", "Marker name:", text=marker["label"]
        )
        return bool(accepted and self.rename_marker(time_ms, str(label)))

    def delete_marker_at_playhead(self) -> bool:
        time_ms = quantize_to_frame(self.get_playhead(), self._fps)
        if not any(
            int(marker["time_ms"]) == time_ms for marker in self._markers
        ):
            return False
        return self.delete_marker(time_ms)

    def next_marker(self) -> Optional[int]:
        current = self.get_playhead()
        following = [
            marker["time_ms"]
            for marker in self._markers
            if int(marker["time_ms"]) > current
        ]
        if not following:
            return None
        target = min(following)
        self.set_playhead(target, emit=True)
        return target

    def previous_marker(self) -> Optional[int]:
        current = self.get_playhead()
        earlier = [
            marker["time_ms"]
            for marker in self._markers
            if int(marker["time_ms"]) < current
        ]
        if not earlier:
            return None
        target = max(earlier)
        self.set_playhead(target, emit=True)
        return target

    def _render_markers(self) -> None:
        for item in self._marker_items:
            self.scene.removeItem(item)
        self._marker_items.clear()
        scale = self._scale()
        height = max(1000, len(self._track_headers) * self._track_height + RULER_HEIGHT)
        for marker in self._markers:
            # Phase 3 (Step 3.4): marker colour is the status-dirty token
            # (amber) — no literal colour in painting code.
            marker_color = QColor(active_palette()["status-dirty"])
            line = QGraphicsLineItem(0, RULER_HEIGHT, 0, height)
            line.setPen(QPen(marker_color, 2))
            line.setPos(int(marker["time_ms"]) * scale, 0)
            self.scene.addItem(line)
            self._marker_items.append(line)
            diamond = QGraphicsPolygonItem(
                QPolygonF(
                    [
                        QPointF(-5, 4),
                        QPointF(0, 9),
                        QPointF(5, 4),
                        QPointF(0, -1),
                    ]
                )
            )
            diamond.setBrush(QBrush(marker_color))
            diamond.setPen(QPen(marker_color, 1))
            diamond.setPos(int(marker["time_ms"]) * scale, 0)
            self.scene.addItem(diamond)
            self._marker_items.append(diamond)

    def _apply_ripple(
        self, from_ms: int, delta_ms: int, ignore_ids: tuple
    ) -> None:
        """Shift later clips when ripple is enabled."""
        for cid, new_start in ripple_shift(
            self._item_data(), from_ms, delta_ms, ignore_ids
        ):
            item = self._find_item(cid)
            if item is None:
                continue
            track = int(item.clip_data.get("track_index", 0))
            if self.is_track_locked(track):
                continue
            item.clip_data["start"] = new_start
            item.setPos(
                new_start * self._scale(),
                clip_scene_y(track, self._track_height, LANE_TOP_OFFSET),
            )
            self.clip_moved.emit(item.clip_data, track, new_start)

    def razor_clip(self, item_id: str, split_ms: int) -> None:
        """Split a clip into two distinct items at a frame boundary."""
        split_ms = quantize_to_frame(split_ms, self._fps)
        item = self._find_item(item_id)
        if item is None:
            return
        before = self.snapshot()
        data = dict(item.clip_data)
        track = int(data.get("track_index", 0))
        if self.is_track_locked(track):
            return

        start = int(data.get("start", 0))
        duration = int(data.get("duration", 0))
        segments = razor_segments(
            start,
            duration,
            split_ms,
            int(data.get("in_point_ms", 0)),
            int(data.get("out_point_ms", duration)),
        )
        if not segments:
            return

        self._retire_clip_item(item)
        self._clips.remove(item)
        self._transitions = [
            t
            for t in self._transitions
            if item_id not in (t.get("from_id"), t.get("to_id"))
        ]

        scale = self._scale()
        created: List[Dict] = []
        for new_start, new_duration, in_point, out_point in segments:
            segment = dict(data)
            segment["id"] = self._unique_clip_id(item_id)
            segment["start"] = new_start
            segment["duration"] = new_duration
            segment["in_point_ms"] = in_point
            segment["out_point_ms"] = out_point
            new_item = VisualClipItem(segment, self)
            new_item.ms_to_px = scale
            new_item.is_audio = item.is_audio
            new_item.waveform = list(item.waveform)
            new_item.setPos(
                new_start * scale,
                clip_scene_y(track, self._track_height, LANE_TOP_OFFSET),
            )
            self.scene.addItem(new_item)
            self._clips.append(new_item)
            created.append(segment)

        self.clip_razored.emit(item_id, created)
        self._commit("Razor clip", before)

    def move_clip(self, item_id: str, new_track_index: int, new_start_ms: int):
        """Move clip along timeline (public API, used by non-mouse callers)."""
        if self.is_track_locked(new_track_index):
            return
        item = self._find_item(item_id)
        if item is None:
            return
        before = self.snapshot()
        scale = self._scale()
        item.setPos(
            new_start_ms * scale,
            clip_scene_y(new_track_index, self._track_height, LANE_TOP_OFFSET),
        )
        item.clip_data["start"] = new_start_ms
        item.clip_data["track_index"] = new_track_index
        self._sync_clip_kind(item)
        self.clip_moved.emit(item.clip_data, new_track_index, new_start_ms)
        self._commit("Move clip", before)
