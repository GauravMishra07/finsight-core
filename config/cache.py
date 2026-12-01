# config/cache.py
# Small in-process caches. One uvicorn worker on Render, so process memory is the whole cache;
# it empties on every deploy or idle spin-down, which is fine for these.
import threading
import time
from collections import OrderedDict


class TTLCache:
    """LRU with a per-entry time to live. Thread-safe (sync endpoints run in a thread pool)."""

    def __init__(self, maxsize: int, ttl: float):
        self.maxsize, self.ttl = maxsize, ttl
        self._data: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            hit = self._data.get(key)
            if hit is None:
                return None
            if time.monotonic() - hit[0] > self.ttl:
                del self._data[key]
                return None
            self._data.move_to_end(key)
            return hit[1]

    def clear(self):
        with self._lock:
            self._data.clear()

    def set(self, key, value):
        with self._lock:
            self._data[key] = (time.monotonic(), value)
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)


class RateLimiter:
    """At most `limit` hits per `window` seconds per key (sliding window)."""

    def __init__(self, limit: int, window: float = 60.0):
        self.limit, self.window = limit, window
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > 1000:  # forget idle clients so the dict can't grow without bound
                self._hits = {k: v for k, v in self._hits.items() if now - v[-1] < self.window}
            hits = [t for t in self._hits.get(key, []) if now - t < self.window]
            ok = len(hits) < self.limit
            if ok:
                hits.append(now)
            self._hits[key] = hits
            return ok
