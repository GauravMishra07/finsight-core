# tests/test_auth_routes.py: the account and session flows against a real Postgres.
# Needs TEST_DATABASE_URL (a throwaway DB: tables are truncated), e.g. a Neon branch or
#   docker run -d -p 5433:5432 -e POSTGRES_PASSWORD=dev -e POSTGRES_DB=finsight postgres:17-alpine
#   TEST_DATABASE_URL=postgresql://postgres:dev@localhost:5433/finsight python -m tests.test_auth_routes
# Mounts only the auth router, so it doesn't import the pipeline (Pinecone etc.).
import os
import re

import psycopg
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

import time

from config import cache, db
from config.cache import RateLimiter, RedisRateLimiter, SharedCache
from config.settings import settings
from src import usage
from src.auth import routes, security as sec

URL = os.environ.get("TEST_DATABASE_URL", "")
REDIS = os.environ.get("TEST_REDIS_URL", "")  # optional, e.g. docker run -d -p 6380:6379 redis:7-alpine
H = {"X-Requested-With": "fetch"}
PW = "A long password 1!"
SENT = []  # (to, link, new) of every captured email


def _app():
    settings.database_url, settings.jwt_secrets, settings.redis_url = URL, ["test-" + "x" * 40], ""
    db._pool = None
    app = FastAPI()
    app.include_router(routes.router)

    @app.get("/protected")
    def protected(user: dict = Depends(routes.current_user)):
        return user
    return app


def _reset_state():
    cache._redis, cache._down_until = None, 0.0
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute(open("db/schema.sql", encoding="utf-8").read())
        c.execute("truncate users, refresh_tokens, password_resets, memo_costs restart identity cascade")
    for name in ("login_ip", "login_fail", "signup_ip", "forgot_ip", "forgot_email", "reset_ip", "refresh_ip"):
        old = getattr(routes, name)
        setattr(routes, name, RateLimiter(old.limit, old.window))
    routes._versions = SharedCache("tv", 3600)
    SENT.clear()
    routes.send_reset_link = lambda to, link, new=False: SENT.append((to, link, new))


def _sql(q, *a):
    with psycopg.connect(URL, autocommit=True) as c:
        cur = c.execute(q, a)
        return cur.fetchall() if cur.description else None


def _client():
    return TestClient(_app())


def _token():
    return re.search(r"token=([\w-]+)", SENT[-1][1]).group(1)


def _signup(c, email):
    """Sign up, set the password through the emailed link, log in."""
    assert c.post("/api/v1/auth/signup", json={"email": email}, headers=H).status_code == 200
    assert c.post("/api/v1/auth/reset", json={"token": _token(), "password": PW}, headers=H).status_code == 200
    return c.post("/api/v1/auth/login", json={"email": email, "password": PW}, headers=H)


def _bearer(r):
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_signup_login_me_and_validation():
    _reset_state()
    c = _client()
    assert c.post("/api/v1/auth/signup", json={"email": "a@b.co"}).status_code == 403  # no CSRF header
    for bad in ("nope", "a@b", "a@b..co", ".a@b.co", "a..b@b.co", "a@-b.co", "a@b.c", "a@b.123", "a,b@b.co", "a b@b.co", "a@b@c.co"):
        assert c.post("/api/v1/auth/signup", json={"email": bad}, headers=H).status_code == 422, bad
    for good in ("first.last+tag@mail.example.co.in", "o'neil_1@ex-ample.com"):
        assert re.match(routes.EMAIL, good), good

    # No password works until the emailed link has been used.
    r = c.post("/api/v1/auth/signup", json={"email": "  Ann@Example.COM "}, headers=H)
    assert r.status_code == 200 and "set-cookie" not in r.headers and "access_token" not in r.json()
    assert SENT[-1][0] == "ann@example.com" and SENT[-1][2] is True
    assert c.post("/api/v1/auth/login", json={"email": "ann@example.com", "password": PW}, headers=H).status_code == 401
    for weak in ("Short 1!", "no uppercase 1!", "No special char 1", "X!" * 65):
        assert c.post("/api/v1/auth/reset", json={"token": _token(), "password": weak}, headers=H).status_code == 422, weak
    assert c.post("/api/v1/auth/reset", json={"token": _token(), "password": PW}, headers=H).status_code == 200
    first, r = r, c.post("/api/v1/auth/login", json={"email": "ann@example.com", "password": PW}, headers=H)
    assert r.status_code == 200 and r.json()["user"]["email"] == "ann@example.com"
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/api/v1/auth" in cookie and "Max-Age" in cookie
    assert r.headers["cache-control"] == "no-store"
    again = c.post("/api/v1/auth/signup", json={"email": "ann@example.com"}, headers=H)
    assert again.json() == first.json() and SENT[-1][2] is False  # existing account: same answer, a reset email instead

    stored = _sql("select password_hash from users")[0][0]
    assert stored.startswith("$argon2id$") and PW not in stored
    assert _sql("select count(*) from refresh_tokens")[0][0] == 1 and _sql("select token_hash from refresh_tokens")[0][0] \
        == sec.token_hash(c.cookies.get("rt"))  # only the hash is stored

    assert c.get("/api/v1/auth/me", headers={**H, **_bearer(r)}).json()["email"] == "ann@example.com"
    assert c.get("/protected").status_code == 401
    assert c.get("/protected", headers={"Authorization": "Bearer junk"}).status_code == 401

    r = c.post("/api/v1/auth/login", json={"email": "ANN@example.com", "password": PW, "remember": False}, headers=H)
    assert r.status_code == 200 and "Max-Age" not in r.headers["set-cookie"]  # session cookie
    cap = _sql("select family_expires_at - created_at from refresh_tokens order by id desc limit 1")[0][0]
    assert cap.total_seconds() <= 24 * 3600 + 5


def test_login_errors_dont_leak_and_lock_out():
    _reset_state()
    c = _client()
    _signup(c, "b@b.co")
    wrong = c.post("/api/v1/auth/login", json={"email": "b@b.co", "password": "nope"}, headers=H)
    unknown = c.post("/api/v1/auth/login", json={"email": "who@b.co", "password": "nope"}, headers=H)
    assert wrong.status_code == unknown.status_code == 401 and wrong.json() == unknown.json()
    for _ in range(4):
        c.post("/api/v1/auth/login", json={"email": "b@b.co", "password": "nope"}, headers=H)
    locked = c.post("/api/v1/auth/login", json={"email": "b@b.co", "password": PW}, headers=H)
    assert locked.status_code == 429  # even the right password, until the window passes


def test_refresh_rotation_grace_and_reuse_detection():
    _reset_state()
    c = _client()
    first = _signup(c, "c@b.co")
    rt0 = c.cookies.get("rt")
    assert c.post("/api/v1/auth/refresh").status_code == 403  # CSRF header required
    r1 = c.post("/api/v1/auth/refresh", headers=H)
    rt1 = c.cookies.get("rt")
    assert r1.status_code == 200 and rt1 != rt0 and r1.json()["access_token"] != first.json()["access_token"]
    old = _sql("select revoked_at, replaced_by from refresh_tokens where token_hash = %s", sec.token_hash(rt0))[0]
    assert old[0] is not None and old[1] is not None

    # Another tab still holding rt0 within 10 s: gets its own token in the same family, nothing is revoked.
    c.cookies.set("rt", rt0, path="/api/v1/auth")
    assert c.post("/api/v1/auth/refresh", headers=H).status_code == 200
    assert _sql("select count(distinct family), count(*) filter (where revoked_at is null) from refresh_tokens")[0] == (1, 2)

    # rt0 replayed after the grace window: theft. The whole family dies, including the live tokens.
    _sql("update refresh_tokens set revoked_at = now() - interval '1 minute' where token_hash = %s", sec.token_hash(rt0))
    c.cookies.set("rt", rt0, path="/api/v1/auth")
    r = c.post("/api/v1/auth/refresh", headers=H)
    assert r.status_code == 401 and 'rt=""' in r.headers["set-cookie"]
    assert _sql("select count(*) from refresh_tokens where revoked_at is null")[0][0] == 0
    c.cookies.set("rt", rt1, path="/api/v1/auth")
    assert c.post("/api/v1/auth/refresh", headers=H).status_code == 401


def test_absolute_cap_and_idle_expiry():
    _reset_state()
    c = _client()
    _signup(c, "d@b.co")
    _sql("update refresh_tokens set family_expires_at = now() - interval '1 second'")
    assert c.post("/api/v1/auth/refresh", headers=H).status_code == 401
    c.post("/api/v1/auth/login", json={"email": "d@b.co", "password": PW}, headers=H)
    _sql("update refresh_tokens set expires_at = now() - interval '1 second' where revoked_at is null")
    assert c.post("/api/v1/auth/refresh", headers=H).status_code == 401
    c.post("/api/v1/auth/login", json={"email": "d@b.co", "password": PW}, headers=H)
    assert _sql("select count(*) from refresh_tokens where expires_at < now()")[0][0] == 0  # login cleans up expired rows


def test_logout_and_logout_all():
    _reset_state()
    a, b = _client(), _client()
    ra = _signup(a, "e@b.co")
    rb = b.post("/api/v1/auth/login", json={"email": "e@b.co", "password": PW}, headers=H)
    assert a.post("/api/v1/auth/logout", headers=H).status_code == 200
    assert a.post("/api/v1/auth/refresh", headers=H).status_code == 401
    assert b.post("/api/v1/auth/refresh", headers=H).status_code == 200  # other device unaffected
    rb = b.post("/api/v1/auth/refresh", headers=H)
    assert b.get("/protected", headers=_bearer(ra)).status_code == 200  # access tokens live until exp...
    assert b.post("/api/v1/auth/logout-all", headers={**H, **_bearer(rb)}).status_code == 200
    assert b.get("/protected", headers=_bearer(ra)).status_code == 401  # ...unless token_version moved
    assert b.get("/protected", headers=_bearer(rb)).status_code == 401
    assert b.post("/api/v1/auth/refresh", headers=H).status_code == 401


def test_forgot_and_reset():
    _reset_state()
    c = _client()
    r0 = _signup(c, "f@b.co")
    known = c.post("/api/v1/auth/forgot", json={"email": "f@b.co"}, headers=H)
    unknown = c.post("/api/v1/auth/forgot", json={"email": "nobody@b.co"}, headers=H)
    assert known.json() == unknown.json() and len(SENT) == 2  # sign-up + forgot
    token = _token()
    assert _sql("select count(*) from password_resets where token_hash = %s", sec.token_hash(token))[0][0] == 1

    new = "A brand new password!"
    assert c.post("/api/v1/auth/reset", json={"token": token, "password": new}, headers=H).status_code == 200
    assert c.post("/api/v1/auth/reset", json={"token": token, "password": new}, headers=H).status_code == 400  # single use
    assert c.get("/protected", headers=_bearer(r0)).status_code == 401  # old sessions ended
    assert c.post("/api/v1/auth/refresh", headers=H).status_code == 401
    assert c.post("/api/v1/auth/login", json={"email": "f@b.co", "password": PW}, headers=H).status_code == 401
    assert c.post("/api/v1/auth/login", json={"email": "f@b.co", "password": new}, headers=H).status_code == 200

    c.post("/api/v1/auth/forgot", json={"email": "f@b.co"}, headers=H)
    expired = _token()
    _sql("update password_resets set expires_at = now() - interval '1 second'")
    assert c.post("/api/v1/auth/reset", json={"token": expired, "password": new}, headers=H).status_code == 400


def test_google_links_and_drops_unverified_password():
    _reset_state()
    c = _client()
    real = sec.verify_google
    routes.sec.verify_google = lambda cred: {"sub": "g-1", "email": "g@b.co"}
    try:
        squatter = _signup(c, "g@b.co")  # someone else's email
        r = c.post("/api/v1/auth/google", json={"credential": "x" * 20}, headers=H)
        assert r.status_code == 200 and r.json()["user"]["email"] == "g@b.co"
        assert _sql("select google_sub, password_hash from users")[0] == ("g-1", None)
        assert c.get("/protected", headers=_bearer(squatter)).status_code == 401  # squatter's session is gone
        assert c.post("/api/v1/auth/login", json={"email": "g@b.co", "password": PW}, headers=H).status_code == 401
        assert c.post("/api/v1/auth/google", json={"credential": "x" * 20}, headers=H).status_code == 200  # by sub now
        assert _sql("select count(*) from users")[0][0] == 1

        routes.sec.verify_google = lambda cred: {"sub": "g-2", "email": "g@b.co"}
        assert c.post("/api/v1/auth/google", json={"credential": "x" * 20}, headers=H).status_code == 409

        def reject(cred):
            raise sec.InvalidToken("bad")
        routes.sec.verify_google = reject
        assert c.post("/api/v1/auth/google", json={"credential": "x" * 20}, headers=H).status_code == 401
    finally:
        routes.sec.verify_google = real


def test_database_down_is_a_503():
    _reset_state()
    settings.database_url = ""
    db._pool = None
    c = TestClient(FastAPI(routes=routes.router.routes))
    try:
        r = c.post("/api/v1/auth/login", json={"email": "h@b.co", "password": PW}, headers=H)
        assert r.status_code == 503 and "DATABASE_URL" not in r.text
    finally:
        settings.database_url = URL


def test_redis_limits_and_breaker():
    if not REDIS:
        return
    settings.redis_url, cache._redis, cache._down_until = REDIS, None, 0.0
    try:
        lim = RedisRateLimiter("test", 2, 60)
        lim.reset("k")
        assert lim.allow("k") and lim.peek("k") and lim.allow("k") and not lim.peek("k") and not lim.allow("k")
        assert cache.redis_client().ttl("rl:test:k") > 0  # the window expires on its own
        lim.reset("k")
        assert lim.peek("k")
        tv = SharedCache("tvtest", 60)
        tv.set(7, 3)
        assert tv.get(7) == "3" and cache.redis_client().get("tvtest:7") == "3"

        settings.redis_url, cache._redis = "redis://127.0.0.1:1/0", None  # nothing listens there
        t = time.monotonic()
        for _ in range(5):
            lim.allow("x")
        assert time.monotonic() - t < 3  # one timeout, then the breaker skips Redis
        assert cache.redis_client() is None
    finally:
        settings.redis_url, cache._redis, cache._down_until = "", None, 0.0


def test_missing_jwt_secret_in_production_is_a_503_before_any_write():
    # The production 500 of 13 Dec: sign-up saved the user, then failed to sign a token.
    _reset_state()
    c = _client()
    settings.production, settings.jwt_secrets = True, []
    try:
        r = c.post("/api/v1/auth/signup", json={"email": "nokey@b.co"}, headers=H)
        assert r.status_code == 503, r.text
        assert _sql("select count(*) from users where email = 'nokey@b.co'")[0][0] == 0
    finally:
        settings.production, settings.jwt_secrets = False, ["test-" + "x" * 40]


def test_missing_tables_is_a_503():
    _reset_state()
    c = _client()
    _sql("alter table users rename to users_away")
    try:
        r = c.post("/api/v1/auth/login", json={"email": "t@b.co", "password": PW}, headers=H)
        assert r.status_code == 503, r.text
    finally:
        _sql("alter table users_away rename to users")



def test_memo_costs_by_month():
    _reset_state()
    _app()
    a, b = [r[0] for r in _sql("insert into users (email) values ('a@x.com'), ('b@x.com') returning id")]
    call = {"node": "underwriter", "model": "m", "input": 10, "output": 5, "cost": 0.004, "fallback": True, "ms": 1}
    t = {"cost_usd": 0.004, "tokens": {"input": 10, "output": 5}, "llm": [call]}
    for user in (a, a, a, a, b):
        usage.record_memo(user, "KO", t)
    # a's memos: two now, one just before this month (UTC), one 13 months back (outside the window)
    ids = [r[0] for r in _sql("select id from memo_costs where user_id = %s order by id", a)]
    start = "date_trunc('month', now() at time zone 'utc') at time zone 'utc'"
    _sql(f"update memo_costs set created_at = {start} - interval '1 second' where id = %s", ids[0])
    _sql(f"update memo_costs set created_at = {start} - interval '13 months' where id = %s", ids[1])
    out = usage.memo_costs(a)
    assert [(m["memos"], m["cost_usd"], m["tokens"]) for m in out["months"]] == [(2, 0.008, 30), (1, 0.004, 15)]
    assert out["months"][0]["month"] == out["month"] > out["months"][1]["month"]
    assert len(out["memos"]) == 2 and out["memos"][0]["calls"] == [{k: call[k] for k in usage.CALL_KEYS}]
    _sql("delete from users where id = %s", a)  # deleting the account deletes its costs
    assert usage.memo_costs(a)["months"] == [] and len(usage.memo_costs(b)["memos"]) == 1
    usage.record_memo(a, "KO", t)  # fails (no such user) without raising


if __name__ == "__main__":
    if not URL:
        raise SystemExit("set TEST_DATABASE_URL to a throwaway Postgres")
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("auth routes: all checks passed")
