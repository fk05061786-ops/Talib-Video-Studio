"""Wall-clock pacing for continuous preview frame delivery (Qt-free).

Absolute deadlines are used instead of sleeping a fixed interval after each
frame, so decode time does not accumulate into audio/video drift. Frames that
arrive more than ``drop_after`` intervals late are dropped to keep playback
close to real time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Tuple


@dataclass
class FramePacer:
    """Decide when to emit the next decoded frame."""

    fps: float
    drop_after: float = 2.0
    interval: float = field(init=False)
    _anchor: Optional[float] = field(default=None, init=False)
    _index: int = field(default=0, init=False)
    _dropped_last: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        rate = float(self.fps) if self.fps and self.fps > 0 else 30.0
        self.interval = 1.0 / rate
        self.drop_after = max(0.0, float(self.drop_after))

    def schedule(self, now: float) -> Tuple[float, bool, int]:
        """Return ``(sleep_seconds, drop, frame_index)`` for the next frame.

        ``frame_index`` counts every decoded frame, including dropped ones, so
        callers can map an emitted frame back to its timeline position.
        """
        if self._anchor is None:
            self._anchor = float(now)
        index = self._index
        self._index += 1
        deadline = self._anchor + index * self.interval
        late = float(now) - deadline
        very_late = late > self.interval * self.drop_after
        drop = very_late and not self._dropped_last
        if very_late:
            self._anchor = float(now) - index * self.interval
            late = 0.0
        self._dropped_last = drop
        sleep = 0.0 if late >= 0 else -late
        return sleep, drop, index


__all__ = ["FramePacer"]
