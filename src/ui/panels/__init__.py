"""UI Panels for Talib Video Studio."""

from .base_panel import BasePanel
from .media_bin import MediaBinPanel
from .monitor import MonitorPanel
from .timeline import TimelinePanel
from .export_panel import ExportPanel
from .workspace import ColorPanel, EffectControlsPanel, EffectsPanel, PropertiesPanel
from .subtitles import CaptionsPanel

__all__ = [
    "BasePanel",
    "MediaBinPanel",
    "MonitorPanel",
    "TimelinePanel",
    "ExportPanel",
    "EffectsPanel",
    "EffectControlsPanel",
    "PropertiesPanel",
    "ColorPanel",
    "CaptionsPanel",
]
