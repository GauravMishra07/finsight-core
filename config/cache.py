# config/cache.py
# Small in-process caches. One uvicorn worker on Render, so process memory is the whole cache;
# it empties on every deploy or idle spin-down, which is fine for these.
# Auth state that must survive restarts and be shared across instances (login limits, lockouts, token versions)
# goes to Redis when REDIS_URL is set (Upstash), through make_limiter / SharedCache below.
import logging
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

    def peek(self, key: str) -> bool:
        """Would allow() pass? Doesn't count a hit (login lockout checks before the password is verified)."""
        now = time.monotonic()
        with self._lock:
            return len([t for t in self._hits.get(key, []) if now - t < self.window]) < self.limit

    def reset(self, key: str):
        with self._lock:
            self._hits.pop(key, None)


log = logging.getLogger(__name__)
_redis = None
_down_until = 0.0  # circuit breaker: after a failure, skip Redis for 30 s so an outage costs one timeout, not one per call


def redis_client():
    """Shared Redis client; None without REDIS_URL or while the breaker is open."""
    global _redis
    from config.settings import settings
    if not settings.redis_url or time.monotonic() < _down_until:
        return None
    if _redis is None:
        import redis
        _redis = redis.Redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2)
    return _redis


def _redis_failed(e: Exception):
    global _down_until
    _down_until = time.monotonic() + 30
    log.warning(f"redis unavailable for 30 s, using in-process state: {e}")


class RedisRateLimiter:
    """Same interface as RateLimiter, as a fixed window in Redis (INCR + EXPIRE): shared and restart-proof.
    While Redis is unreachable it uses an in-process limiter instead of failing every login."""

    def __init__(self, name: str, limit: int, window: float):
        self.name, self.limit, self.window = name, limit, int(window)
        self.local = RateLimiter(limit, window)

    def _k(self, key: str) -> str:
        return f"rl:{self.name}:{key}"

    def allow(self, key: str) -> bool:
        r = redis_client()
        if r:
            try:
                p = r.pipeline()
                p.incr(self._k(key))
                p.expire(self._k(key), self.window, nx=True)
                return p.execute()[0] <= self.limit
            except Exception as e:
                _redis_failed(e)
        return self.local.allow(key)

    def peek(self, key: str) -> bool:
        r = redis_client()
        if r:
            try:
                return int(r.get(self._k(key)) or 0) < self.limit
            except Exception as e:
                _redis_failed(e)
        return self.local.peek(key)

    def reset(self, key: str):
        self.local.reset(key)
        r = redis_client()
        if r:
            try:
                r.delete(self._k(key))
            except Exception as e:
                _redis_failed(e)


def make_limiter(name: str, limit: int, window: float):
    from config.settings import settings
    return RedisRateLimiter(name, limit, window) if settings.redis_url else RateLimiter(limit, window)


class SharedCache:
    """Small string cache: Redis when configured, else an in-process TTLCache. Writes go to both, so a single
    instance stays exact even if Redis blips."""

    def __init__(self, name: str, ttl: int, maxsize: int = 10_000):
        self.name, self.ttl, self.local = name, ttl, TTLCache(maxsize, ttl)

    def get(self, key):
        r = redis_client()
        if r:
            try:
                return r.get(f"{self.name}:{key}")
            except Exception as e:
                _redis_failed(e)
        return self.local.get(key)

    def set(self, key, value):
        self.local.set(key, str(value))
        r = redis_client()
        if r:
            try:
                r.set(f"{self.name}:{key}", value, ex=self.ttl)
            except Exception as e:
                _redis_failed(e)
