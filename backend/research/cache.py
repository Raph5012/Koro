"""Small thread-safe in-memory cache with per-entry expiry. Research results for "what happened today" expire in
minutes; timeless lookups (an artist's MusicBrainz id) last hours."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable

# Seconds to keep results, by how fresh the information must be.
TTL = {"day": 10 * 60, "week": 60 * 60, "month": 3 * 60 * 60, "year": 12 * 60 * 60, "any": 24 * 60 * 60}


class TTLCache:
    def __init__(self, max_items: int = 500):
        self._data: dict[Any, tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self._max = max_items

    def get(self, key):
        with self._lock:
            hit = self._data.get(key)
            if hit is None:
                return None
            expires, value = hit
            if expires < time.monotonic():
                del self._data[key]
                return None
            return value

    def set(self, key, value, ttl: float) -> None:
        with self._lock:
            if len(self._data) >= self._max:
                now = time.monotonic()
                for k in [k for k, (e, _) in self._data.items() if e < now] or [next(iter(self._data))]:
                    self._data.pop(k, None)
            self._data[key] = (time.monotonic() + ttl, value)

    def remember(self, key, ttl: float, compute: Callable[[], Any], keep: Callable[[Any], bool] = bool):
        """Cached value, or compute it and keep it when keep(value) is true (empty results are not cached)."""
        value = self.get(key)
        if value is None:
            value = compute()
            if keep(value):
                self.set(key, value, ttl)
        return value

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
