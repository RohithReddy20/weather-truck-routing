"""Tiny thread-safe in-memory TTL cache (per process; no Redis by design)."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Hashable


class TTLCache:
    def __init__(self, ttl_seconds: float, maxsize: int = 4096, clock: Callable[[], float] = time.monotonic):
        self.ttl = ttl_seconds
        self.maxsize = maxsize
        self._clock = clock
        self._data: OrderedDict[Hashable, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: Hashable, default: Any = None) -> Any:
        with self._lock:
            item = self._data.get(key)
            if item is None:
                return default
            expires, value = item
            if expires < self._clock():
                del self._data[key]
                return default
            self._data.move_to_end(key)
            return value

    def set(self, key: Hashable, value: Any) -> None:
        with self._lock:
            now = self._clock()
            self._data[key] = (now + self.ttl, value)
            self._data.move_to_end(key)
            # The front holds the least recently used entries (one shared TTL), so
            # expired ones collect there: drop them, then enforce the size cap.
            while self._data:
                oldest_key, (expires, _) = next(iter(self._data.items()))
                if expires >= now and len(self._data) <= self.maxsize:
                    break
                del self._data[oldest_key]

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)
