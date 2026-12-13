# config/db.py: one small Postgres pool, opened on first use so the app still starts (and /health answers)
# without DATABASE_URL. Endpoints are plain `def` running in FastAPI's thread pool, so sync psycopg fits.
import threading

from psycopg_pool import ConnectionPool

from config.settings import settings

_pool: ConnectionPool | None = None
_lock = threading.Lock()


class DatabaseUnavailable(RuntimeError):
    pass


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        with _lock:
            if _pool is None:
                if not settings.database_url:
                    raise DatabaseUnavailable("DATABASE_URL is not set")
                _pool = ConnectionPool(
                    settings.database_url,
                    min_size=0,       # no idle connections, so Neon can autosuspend (free compute hours)
                    max_size=4,       # thread pool is 40, but auth queries are ~ms; Neon's pooler fans in anyway
                    max_idle=60,
                    timeout=15,       # a suspended Neon compute takes a second or two to wake
                    # prepare_threshold=None: Neon's pooled endpoint is PgBouncer in transaction mode (no prepared statements)
                    kwargs={"prepare_threshold": None, "connect_timeout": 10},
                    open=True,
                )
    return _pool


def connection():
    """`with connection() as conn:` commits on success, rolls back on error."""
    return pool().connection()
