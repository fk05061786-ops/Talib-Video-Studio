"""Bounded LRU cache for decoded timeline preview frames (Qt-free)."""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Dict, Optional

DEFAULT_FRAME_BUDGET = 192 * 1024 * 1024


@dataclass(frozen=True)
class CachedFrame:
    """One decoded RGB24 frame held by the preview cache."""

    key: str
    data: bytes
    width: int
    height: int
    revision: str
    frame: int

    @property
    def bytes(self) -> int:
        return len(self.data)


def preview_frame_key(
    revision: str,
    frame: int,
    width: int,
    height: int,
    mode: str = "full",
    extra_state: Optional[Dict[str, Any]] = None,
) -> str:
    """Return a stable key including revision, frame, resolution and state."""
    payload = {
        "revision": str(revision),
        "frame": int(frame),
        "width": int(width),
        "height": int(height),
        "mode": str(mode or "full").lower(),
        "extra": extra_state or {},
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:32]


class PreviewFrameCache:
    """Thread-safe LRU frame cache with a hard byte budget."""

    def __init__(self, budget_bytes: int = DEFAULT_FRAME_BUDGET) -> None:
        self.budget = max(1, int(budget_bytes))
        self._items: "OrderedDict[str, CachedFrame]" = OrderedDict()
        self._used = 0
        self._hits = 0
        self._misses = 0
        self._lock = threading.RLock()

    @property
    def used_bytes(self) -> int:
        with self._lock:
            return self._used

    @property
    def count(self) -> int:
        with self._lock:
            return len(self._items)

    def get(self, key: str) -> Optional[CachedFrame]:
        with self._lock:
            item = self._items.get(key)
            if item is None:
                self._misses += 1
                return None
            self._items.move_to_end(key)
            self._hits += 1
            return item

    def put(
        self,
        key: str,
        data: bytes,
        width: int,
        height: int,
        revision: str = "",
        frame: int = -1,
    ) -> bool:
        """Store a frame if it fits; evict LRU entries to stay under budget."""
        payload = bytes(data)
        size = len(payload)
        if size > self.budget:
            return False
        item = CachedFrame(
            key=key,
            data=payload,
            width=width,
            height=height,
            revision=str(revision),
            frame=int(frame),
        )
        with self._lock:
            previous = self._items.pop(key, None)
            if previous is not None:
                self._used -= previous.bytes
            while self._items and self._used + size > self.budget:
                _old_key, old = self._items.popitem(last=False)
                self._used -= old.bytes
            self._items[key] = item
            self._used += size
        return True

    def invalidate_revision(self, revision: str) -> int:
        """Drop every frame belonging to *revision*; return removed count."""
        removed = 0
        with self._lock:
            for key in [key for key, item in self._items.items() if item.revision == revision]:
                item = self._items.pop(key)
                self._used -= item.bytes
                removed += 1
        return removed

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._used = 0

    def stats(self) -> Dict[str, int]:
        with self._lock:
            return {
                "count": len(self._items),
                "bytes": self._used,
                "budget": self.budget,
                "hits": self._hits,
                "misses": self._misses,
            }


__all__ = [
    "DEFAULT_FRAME_BUDGET",
    "CachedFrame",
    "PreviewFrameCache",
    "preview_frame_key",
]
