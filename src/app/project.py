"""Project state management for Talib Video Studio.

Handles project creation, media clip management, timeline sequences,
and project persistence.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import List, Dict, Optional, Any
from datetime import datetime


@dataclass
class MediaClip:
    """Represents a media clip in the project."""

    id: str
    name: str
    path: Path
    duration: float  # seconds
    resolution: str  # "widthxheight"
    fps: float
    format: str
    size: int  # bytes
    imported_at: datetime
    # Project-panel fields (Step 1): display name never renames the file on
    # disk; bin_id None means the clip lives in the Unsorted pseudo-bin.
    # Both carry defaults so pre-bin dictionaries still load via from_dict.
    display_name: str = ""
    bin_id: Optional[str] = None
    # Stream composition from ffprobe (defaults keep legacy clips/projects
    # loading and behaving as before: assumed video+audio present).
    has_video: bool = True
    has_audio: bool = True
    video_codec: str = ""
    audio_codec: str = ""
    pix_fmt: str = ""
    bit_rate: int = 0
    width: int = 0
    height: int = 0

    @property
    def label(self) -> str:
        """Name shown in the Project panel (display name, else file name)."""
        return self.display_name or self.name

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        data = asdict(self)
        data["path"] = str(self.path)
        data["imported_at"] = self.imported_at.isoformat()
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> MediaClip:
        """Create from dictionary."""
        data["path"] = Path(data["path"])
        data["imported_at"] = datetime.fromisoformat(data["imported_at"])
        return cls(**data)


@dataclass
class Bin:
    """A flat Project-panel folder holding media clips (Step 1 model)."""

    id: str
    name: str

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Bin":
        return cls(id=str(data["id"]), name=str(data.get("name", "")))


@dataclass
class TimelineTrack:
    """Represents a timeline track."""

    id: str
    name: str
    type: str  # "video", "audio", "subtitle"
    clips: List[Dict[str, Any]]  # clip_id, start, end, track_index

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> TimelineTrack:
        return cls(**data)


@dataclass
class Sequence:
    """Represents a timeline sequence."""

    id: str
    name: str
    duration: float
    tracks: List[TimelineTrack]
    settings: Dict[str, Any]  # resolution, fps, etc.

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["tracks"] = [track.to_dict() for track in self.tracks]
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Sequence:
        data["tracks"] = [TimelineTrack.from_dict(t) for t in data["tracks"]]
        return cls(**data)


class Project:
    """Manages project state and persistence."""

    def __init__(self, name: str = "Untitled Project") -> None:
        self.name = name
        self.created_at = datetime.now()
        self.modified_at = datetime.now()
        self.media_clips: List[MediaClip] = []
        self.bins: List[Bin] = []
        self.sequences: List[Sequence] = []
        self.current_sequence_id: Optional[str] = None
        self.settings: Dict[str, Any] = {
            "resolution": "1920x1080",
            "fps": 30.0,
            "format": "mp4",
        }

    def add_clip(self, clip: MediaClip) -> None:
        """Add a media clip to the project."""
        self.media_clips.append(clip)
        self.modified_at = datetime.now()

    def remove_clip(self, clip_id: str) -> bool:
        """Remove a media clip from the project."""
        for i, clip in enumerate(self.media_clips):
            if clip.id == clip_id:
                del self.media_clips[i]
                self.modified_at = datetime.now()
                return True
        return False

    def get_clip(self, clip_id: str) -> Optional[MediaClip]:
        """Get a media clip by ID."""
        for clip in self.media_clips:
            if clip.id == clip_id:
                return clip
        return None

    # -- Project-panel bins (flat; clips are never deleted with a bin) ------

    def _next_bin_id(self) -> str:
        used = {b.id for b in self.bins}
        number = 1
        while f"b{number}" in used:
            number += 1
        return f"b{number}"

    def add_bin(self, name: str, bin_id: Optional[str] = None) -> Bin:
        """Create a bin and return it (id generated when not supplied)."""
        new_bin = Bin(id=bin_id or self._next_bin_id(), name=name)
        self.bins.append(new_bin)
        self.modified_at = datetime.now()
        return new_bin

    def get_bin(self, bin_id: Optional[str]) -> Optional[Bin]:
        for existing in self.bins:
            if existing.id == bin_id:
                return existing
        return None

    def rename_bin(self, bin_id: str, name: str) -> bool:
        existing = self.get_bin(bin_id)
        if existing is None:
            return False
        existing.name = name
        self.modified_at = datetime.now()
        return True

    def remove_bin(self, bin_id: str) -> bool:
        """Delete a bin; its clips fall back to Unsorted, never deleted."""
        for index, existing in enumerate(self.bins):
            if existing.id == bin_id:
                del self.bins[index]
                for clip in self.media_clips:
                    if clip.bin_id == bin_id:
                        clip.bin_id = None
                self.modified_at = datetime.now()
                return True
        return False

    def move_clips(self, clip_ids, bin_id: Optional[str]) -> int:
        """Move clips into a bin (``bin_id=None`` = Unsorted).

        Master clip order is never changed — only ``bin_id`` is.
        Returns how many clips actually changed bin; an unknown bin id
        moves nothing.
        """
        if bin_id is not None and self.get_bin(bin_id) is None:
            return 0
        wanted = set(clip_ids or [])
        moved = 0
        for clip in self.media_clips:
            if clip.id in wanted and clip.bin_id != bin_id:
                clip.bin_id = bin_id
                moved += 1
        if moved:
            self.modified_at = datetime.now()
        return moved

    def create_sequence(self, name: str, settings: Optional[Dict[str, Any]] = None) -> Sequence:
        """Create a new timeline sequence."""
        sequence_id = f"seq_{len(self.sequences) + 1}"
        sequence = Sequence(
            id=sequence_id,
            name=name,
            duration=0.0,
            tracks=[],
            settings=settings or self.settings.copy(),
        )
        self.sequences.append(sequence)
        self.current_sequence_id = sequence_id
        self.modified_at = datetime.now()
        return sequence

    def get_current_sequence(self) -> Optional[Sequence]:
        """Get the currently active sequence."""
        if not self.current_sequence_id:
            return None
        for seq in self.sequences:
            if seq.id == self.current_sequence_id:
                return seq
        return None

    def save_project(self, path: Path) -> bool:
        """Save project to JSON file."""
        try:
            project_data = {
                "name": self.name,
                "created_at": self.created_at.isoformat(),
                "modified_at": self.modified_at.isoformat(),
                "media_clips": [clip.to_dict() for clip in self.media_clips],
                "sequences": [seq.to_dict() for seq in self.sequences],
                "current_sequence_id": self.current_sequence_id,
                "settings": self.settings,
            }

            with open(path, "w", encoding="utf-8") as f:
                json.dump(project_data, f, indent=2)

            return True
        except Exception:
            return False

    def load_project(self, path: Path) -> bool:
        """Load project from JSON file."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                project_data = json.load(f)

            self.name = project_data["name"]
            self.created_at = datetime.fromisoformat(project_data["created_at"])
            self.modified_at = datetime.fromisoformat(project_data["modified_at"])
            self.media_clips = [MediaClip.from_dict(clip) for clip in project_data["media_clips"]]
            self.sequences = [Sequence.from_dict(seq) for seq in project_data["sequences"]]
            self.current_sequence_id = project_data["current_sequence_id"]
            self.settings = project_data["settings"]

            return True
        except Exception:
            return False