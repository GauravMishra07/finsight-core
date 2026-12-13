"""Seed fake users (and their sessions) to measure the accounts schema at scale. Never run it against production:
use a Neon branch (`scale-test`) or a local Postgres.

    DATABASE_URL=... python -m scripts.seed_users --users 500000 --sessions 100000

Seeded rows use the reserved .test domain, so `--wipe` can remove exactly them.
"""
import argparse
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import psycopg

from config.settings import settings
from src.auth.security import hash_password

DOMAIN = "seed.finsight.test"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", type=int, default=500_000)
    ap.add_argument("--sessions", type=int, default=100_000, help="active refresh tokens (about 1 in 5 users signed in)")
    ap.add_argument("--wipe", action="store_true", help="delete previously seeded rows and exit")
    a = ap.parse_args()
    if not settings.database_url:
        raise SystemExit("set DATABASE_URL")

    with psycopg.connect(settings.database_url) as conn:
        if a.wipe:
            n = conn.execute("delete from users where email like %s", (f"%@{DOMAIN}",)).rowcount
            print(f"deleted {n} seeded users (their sessions cascade)")
            return
        start = conn.execute("select count(*) from users where email like %s", (f"%@{DOMAIN}",)).fetchone()[0]
        # shortcut: every seeded user shares one real argon2id hash. Hashing 500k passwords would take hours and the
        # login lookup doesn't depend on the hash value; real users each get their own salt and hash.
        shared = hash_password("seed-user-password")
        now = datetime.now(timezone.utc)

        t = time.perf_counter()
        with conn.cursor().copy("copy users (email, password_hash, created_at) from stdin") as cp:
            for i in range(start, start + a.users):
                cp.write_row((f"user{i}@{DOMAIN}", shared, now - timedelta(minutes=i % 525_600)))
        print(f"users: {a.users:,} rows in {time.perf_counter() - t:.1f}s")

        t = time.perf_counter()
        ids = [r[0] for r in conn.execute("select id from users where email like %s order by random() limit %s",
                                          (f"%@{DOMAIN}", a.sessions))]
        with conn.cursor().copy("copy refresh_tokens (user_id, token_hash, family, remember, expires_at, family_expires_at) "
                                "from stdin") as cp:
            for uid in ids:
                cp.write_row((uid, os.urandom(32), uuid.uuid4(), True, now + timedelta(days=14), now + timedelta(days=30)))
        print(f"refresh_tokens: {len(ids):,} rows in {time.perf_counter() - t:.1f}s")
        conn.commit()

    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        conn.execute("vacuum analyze users")
        conn.execute("vacuum analyze refresh_tokens")
    print("done; now run: python -m scripts.db_proof")


if __name__ == "__main__":
    main()
