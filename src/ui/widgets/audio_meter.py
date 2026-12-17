"""Master audio meter strip (Phase 2, Step 2.4).

Custom-painted L/R vertical bars on a -48..0 dBFS scale, segmented
green -> yellow -> red. Levels only ever come from real data: live
decoded PCM peaks from the preview engine while playing, or the
timeline waveform peak at the playhead while paused (see
``src.core.audio_meter``). There is no timer and no synthetic motion.
"""

from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QWidget

from src.core.audio_meter import linear_to_dbfs
from src.ui.colors import active_palette

MIN_DB = -48.0
GREEN_MAX_DB = -9.0
YELLOW_MAX_DB = -1.0


def _fraction(linear: float) -> float:
    """Map a linear amplitude onto the -48..0 dBFS meter scale."""
    db = linear_to_dbfs(max(0.0, float(linear)))
    if db is None:
        return 0.0
    return min(1.0, max(0.0, (db - MIN_DB) / -MIN_DB))


class MasterAudioMeter(QWidget):
    """Vertical master meter shown at the right end of the timeline."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("master-audio-meter")
        self.setMinimumWidth(44)
        self.setFixedWidth(48)
        self._left = 0.0
        self._right = 0.0
        self._mode = "timeline"
        self._expanded = False
        self._update_tooltip()

    # -- data entry points -------------------------------------------------

    def set_live_levels(self, left: float, right: float) -> None:
        """Show live decoded-PCM peaks from preview playback."""
        self._mode = "live"
        self._left = max(0.0, float(left))
        self._right = max(0.0, float(right))
        self._update_tooltip()
        self.update()

    def set_static_peak(self, linear: float) -> None:
        """Show the timeline waveform peak at the playhead (paused)."""
        self._mode = "timeline"
        self._left = max(0.0, float(linear))
        self._right = self._left
        self._update_tooltip()
        self.update()

    def levels(self) -> tuple:
        """Current (left, right) linear peaks, for tests/diagnostics."""
        return (self._left, self._right)

    def set_expanded(self, expanded: bool) -> None:
        """Widen the strip (Audio workspace) or shrink it (Editing)."""
        self._expanded = bool(expanded)
        self.setFixedWidth(76 if self._expanded else 48)
        self.update()

    def is_expanded(self) -> bool:
        return self._expanded

    def _format_db(self, linear: float) -> str:
        db = linear_to_dbfs(linear)
        return "-inf dB" if db is None else f"{db:.1f} dB"

    def _update_tooltip(self) -> None:
        if self._mode == "live":
            text = (
                "Master audio — live preview mix\n"
                f"L {self._format_db(self._left)} · R {self._format_db(self._right)}"
            )
        elif self._left > 0.0:
            text = (
                "Master audio at playhead (timeline peak)\n"
                f"{self._format_db(max(self._left, self._right))}"
            )
        else:
            text = "Master audio\nSilent — no audible clip at the playhead"
        self.setToolTip(text)

    # -- painting ----------------------------------------------------------

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override name
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.fillRect(self.rect(), QColor(active_palette()["bg-mid"]))

        width = self.width()
        label_h = 14
        top = 4
        bottom = self.height() - label_h - 4
        bar_h = max(10, bottom - top)
        track_w = 10 if not self._expanded else 16
        gap = 4
        total_w = track_w * 2 + gap
        x0 = max(2, (width - total_w) // 2 - 8)

        def y_for_db(db: float) -> float:
            frac = (db - MIN_DB) / -MIN_DB
            return bottom - frac * bar_h

        zones = (
            (MIN_DB, GREEN_MAX_DB, active_palette()["meter-green"]),
            (GREEN_MAX_DB, YELLOW_MAX_DB, active_palette()["meter-yellow"]),
            (YELLOW_MAX_DB, 0.0, active_palette()["meter-red"]),
        )
        for index, linear in enumerate((self._left, self._right)):
            x = x0 + index * (track_w + gap)
            painter.fillRect(int(x), int(top), track_w, int(bar_h), QColor(active_palette()["border-dark"]))
            fill = _fraction(linear)
            if fill <= 0.0:
                continue
            level_top = bottom - fill * bar_h
            for db_lo, db_hi, colour in zones:
                zone_top = max(level_top, y_for_db(db_hi))
                zone_bottom = y_for_db(db_lo)
                if zone_bottom - zone_top < 1:
                    continue
                painter.fillRect(
                    int(x) + 1,
                    int(round(zone_top)),
                    track_w - 2,
                    max(1, int(round(zone_bottom - zone_top))),
                    QColor(colour),
                )

        painter.setFont(QFont("Segoe UI", 7))
        painter.setPen(QColor(active_palette()["text-secondary"]))
        for db in (0.0, -12.0, -24.0, -36.0):
            y = y_for_db(db)
            painter.drawLine(x0 + total_w + 2, int(round(y)), x0 + total_w + 6, int(round(y)))
            painter.drawText(x0 + total_w + 8, int(round(y)) + 3, f"{int(db)}")

        painter.setPen(QColor(active_palette()["text-secondary"]))
        labels = "L       R" if not self._expanded else "L           R"
        painter.drawText(2, self.height() - 4, labels)
        painter.end()


__all__ = ["MasterAudioMeter"]
