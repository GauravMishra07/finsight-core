"""Apply db/schema.sql (idempotent). Usage: DATABASE_URL=... python -m scripts.migrate"""
from pathlib import Path

import psycopg

from config.settings import settings

if __name__ == "__main__":
    if not settings.database_url:
        raise SystemExit("set DATABASE_URL (use Neon's direct, non-pooled string for DDL)")
    sql = (Path(__file__).resolve().parent.parent / "db" / "schema.sql").read_text(encoding="utf-8")
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        conn.execute(sql)
    print("schema applied")
