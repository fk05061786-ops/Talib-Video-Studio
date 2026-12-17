"""Code-drawn flat action/transport icons (Premium Phase 2).

Icons are rendered with QPainter at 2x into 18px logical pixmaps, so no
binary assets are needed and HiDPI stays sharp. Colors come from the
palette: text-primary normally, disabled-fg for the disabled pixmap.
Created lazily (a QGuiApplication must exist) and cached per name and
active theme, so switching themes redraws them with the new palette.
"""

from __future__ import annotations

import math
from typing import Callable, Dict

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from src.ui.colors import active_palette, active_theme

_SIZE = 18
_SCALE = 2
# Cache key is (name, theme): a theme switch must not reuse icons drawn
# with the previous palette's colors.
_CACHE: Dict[tuple, QIcon] = {}


def _canvas(color: str) -> tuple[QPixmap, QPainter]:
    pixmap = QPixmap(_SIZE * _SCALE, _SIZE * _SCALE)
    pixmap.setDevicePixelRatio(_SCALE)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.scale(_SCALE, _SCALE)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    return pixmap, painter


def _stroke(color: str, width: float = 1.7) -> QPen:
    pen = QPen(QColor(color))
    pen.setWidthF(width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


def _poly(painter: QPainter, points) -> None:
    path = QPainterPath()
    path.moveTo(*points[0])
    for point in points[1:]:
        path.lineTo(*point)
    path.closeSubpath()
    painter.drawPath(path)


def _play(p: QPainter) -> None:
    _poly(p, [(6, 4), (6, 14), (15, 9)])


def _pause(p: QPainter) -> None:
    p.drawRect(QRectF(5, 4, 3, 10))
    p.drawRect(QRectF(10, 4, 3, 10))


def _stop(p: QPainter) -> None:
    p.drawRect(QRectF(5, 5, 8, 8))


def _prev_frame(p: QPainter) -> None:
    _poly(p, [(11, 4), (11, 14), (5, 9)])
    p.drawRect(QRectF(13, 4, 2, 10))


def _next_frame(p: QPainter) -> None:
    _poly(p, [(7, 4), (7, 14), (13, 9)])
    p.drawRect(QRectF(3, 4, 2, 10))


def _goto_start(p: QPainter) -> None:
    p.drawRect(QRectF(3, 4, 2, 10))
    _poly(p, [(15, 4), (15, 14), (7, 9)])


def _goto_end(p: QPainter) -> None:
    p.drawRect(QRectF(13, 4, 2, 10))
    _poly(p, [(3, 4), (3, 14), (11, 9)])


def _fullscreen(p: QPainter) -> None:
    pen = _stroke(p.brush().color().name(), 1.9)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    for path in (
        [(3, 7), (3, 3), (7, 3)],
        [(11, 3), (15, 3), (15, 7)],
        [(15, 11), (15, 15), (11, 15)],
        [(7, 15), (3, 15), (3, 11)],
    ):
        _poly(p, path)


def _tray(p: QPainter) -> None:
    pen = _stroke(p.brush().color().name())
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    path = QPainterPath()
    path.moveTo(3, 12)
    path.lineTo(3, 15)
    path.lineTo(15, 15)
    path.lineTo(15, 12)
    p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(pen.color()))


def _import(p: QPainter) -> None:
    _poly(p, [(5.5, 8), (12.5, 8), (9, 12.5)])
    p.drawRect(QRectF(8.1, 3, 1.8, 6))
    _tray(p)


def _export(p: QPainter) -> None:
    _poly(p, [(5.5, 9.5), (12.5, 9.5), (9, 5)])
    p.drawRect(QRectF(8.1, 8, 1.8, 6))
    _tray(p)


def _open(p: QPainter) -> None:
    pen = _stroke(p.brush().color().name())
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    path = QPainterPath()
    path.moveTo(3, 5)
    path.lineTo(8, 5)
    path.lineTo(9.5, 7.5)
    path.lineTo(15, 7.5)
    path.lineTo(15, 14)
    path.lineTo(3, 14)
    path.closeSubpath()
    p.drawPath(path)


def _save(p: QPainter) -> None:
    pen = _stroke(p.brush().color().name())
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawRect(QRectF(3.5, 3.5, 11, 11))
    p.drawRect(QRectF(6.5, 3.5, 5, 4))
    p.drawLine(QPointF(6, 10.5), QPointF(12, 10.5))


def _curve_arrow(p: QPainter, mirror: bool) -> None:
    # Sampled arc (center 9,9 r=5.4) from upper-right around to lower-right,
    # arrowhead at the upper-right start pointing outward.
    points = []
    for deg in range(-50, 231, 10):
        rad = math.radians(deg)
        x, y = 9 + 5.4 * math.cos(rad), 9 + 5.4 * math.sin(rad)
        points.append((18 - x, y) if mirror else (x, y))
    if mirror:
        points.reverse()
    pen = _stroke(p.brush().color().name(), 1.8)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    path = QPainterPath()
    path.moveTo(*points[0])
    for point in points[1:]:
        path.lineTo(*point)
    p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(pen.color()))
    head = [(15.8, 2.2), (15.2, 6.8), (11.2, 4.6)]
    _poly(p, [(18 - x, y) if mirror else (x, y) for x, y in head])


def _undo(p: QPainter) -> None:
    _curve_arrow(p, mirror=False)


def _redo(p: QPainter) -> None:
    _curve_arrow(p, mirror=True)


def _proxy(p: QPainter) -> None:
    pen = _stroke(p.brush().color().name(), 1.6)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawRect(QRectF(3.5, 6, 9, 9))
    p.drawRect(QRectF(6, 3, 9, 9))


def _configure(p: QPainter) -> None:
    color = p.brush().color()
    p.setBrush(color)
    for angle in range(0, 360, 60):
        p.save()
        p.translate(9, 9)
        p.rotate(angle)
        p.drawRect(QRectF(3.4, -1.2, 3.6, 2.4))
        p.restore()
    p.drawEllipse(QRectF(4.4, 4.4, 9.2, 9.2))
    p.setCompositionMode(QPainter.CompositionMode_Clear)
    p.drawEllipse(QRectF(7.3, 7.3, 3.4, 3.4))
    p.setCompositionMode(QPainter.CompositionMode_SourceOver)


_DRAW: Dict[str, Callable[[QPainter], None]] = {
    "play": _play,
    "pause": _pause,
    "stop": _stop,
    "prev-frame": _prev_frame,
    "next-frame": _next_frame,
    "goto-start": _goto_start,
    "goto-end": _goto_end,
    "fullscreen": _fullscreen,
    "import": _import,
    "export": _export,
    "open": _open,
    "save": _save,
    "undo": _undo,
    "redo": _redo,
    "proxy": _proxy,
    "configure": _configure,
}


def _render(name: str, color: str) -> QPixmap:
    pixmap, painter = _canvas(color)
    try:
        _DRAW[name](painter)
    finally:
        painter.end()
    return pixmap


def clear_cache() -> None:
    """Drop every cached icon (called when the theme changes)."""
    _CACHE.clear()


def app_icon(name: str) -> QIcon:
    """Return the cached flat icon for *name* (KeyError if unknown)."""
    key = (name, active_theme())
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    if name not in _DRAW:
        raise KeyError(f"unknown icon: {name!r}")
    palette = active_palette()
    icon = QIcon()
    normal = _render(name, palette["text-primary"])
    icon.addPixmap(normal, QIcon.Normal, QIcon.Off)
    icon.addPixmap(normal, QIcon.Normal, QIcon.On)
    icon.addPixmap(normal, QIcon.Active, QIcon.Off)
    icon.addPixmap(_render(name, palette["disabled-fg"]), QIcon.Disabled, QIcon.Off)
    icon.addPixmap(
        _render(name, palette["disabled-fg"]), QIcon.Disabled, QIcon.On
    )
    _CACHE[key] = icon
    return icon


def set_theme_icon(target, name: str) -> None:
    """Set icon *name* on a QAction/QAbstractButton and tag it for re-theming."""
    target.setIcon(app_icon(name))
    target.setProperty("themeIconName", name)


def reapply_theme_icons(app) -> None:
    """Refresh every icon tagged by :func:`set_theme_icon` after a switch."""
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QAbstractButton

    seen = set()

    def refresh(target) -> None:
        if id(target) in seen:
            return
        seen.add(id(target))
        name = target.property("themeIconName")
        if name:
            target.setIcon(app_icon(str(name)))

    for widget in app.allWidgets():
        if isinstance(widget, QAbstractButton):
            refresh(widget)
        for action in widget.actions():
            refresh(action)
        for action in widget.findChildren(QAction):
            refresh(action)
