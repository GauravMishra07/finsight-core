# src/auth/routes.py: accounts and sessions.
#
# Two tokens:
# - access token: 15-min JWT in the JSON body; the browser keeps it in memory and sends it as a Bearer header.
#   Checked on every API call with no database hit (plus a cached token_version lookup for instant revocation).
# - refresh token: opaque 256-bit value in an HttpOnly, SameSite=Strict cookie scoped to /api/v1/auth; only its
#   sha256 is stored. Rotated on every use; replaying a rotated one revokes the whole login (family), except within a
#   10 s grace window that absorbs two tabs refreshing at once.
# The frontend calls these routes through a Vercel rewrite, so the cookie is first-party (see finsight-web/vercel.json).
import ipaddress
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Annotated

import psycopg
from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg_pool import PoolTimeout
from pydantic import AfterValidator, BaseModel, Field, field_validator

from config.cache import SharedCache, make_limiter
from config.db import DatabaseUnavailable, connection
from config.logger import setup_logger
from config.settings import settings
from src.auth import security as sec
from src.auth.mail import send_reset_link

logger = setup_logger(__name__)

PREFIX = "/api/v1/auth"
COOKIE = "rt"
IDLE = timedelta(days=14)          # refresh token unused this long = signed out
REMEMBER_CAP = timedelta(days=30)  # absolute limit of one login, however active
SESSION_CAP = timedelta(hours=24)  # "remember me" off: session cookie, one day at most
GRACE = timedelta(seconds=10)      # a just-rotated token is still accepted once per tab, not treated as theft
RESET_TTL = timedelta(minutes=30)

# name@domain.tld with no stray dots or symbols. Whether the inbox exists is proved by the emailed link, not by this.
EMAIL = (r"^[a-z0-9!#$%&'*+/=?^_`{|}~-]+(\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
         r"@([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]$")
UNAUTHORIZED = {"WWW-Authenticate": "Bearer"}


def _client_ip(http: Request) -> str:
    # Render's proxy puts the real client first in X-Forwarded-For. shortcut: spoofable, fine for a usage limit, not for auth.
    fwd = http.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (http.client.host if http.client else "?")


def require_fetch_header(x_requested_with: str | None = Header(None)):
    """CSRF guard on top of SameSite=Strict: a cross-site form or <img> can't set a custom header."""
    if x_requested_with != "fetch":
        raise HTTPException(status_code=403, detail="Missing X-Requested-With header.")


def require_configured():
    """Without a signing key, sign-up would save the account and then fail to issue a token (a bare 500)."""
    if settings.production and not settings.jwt_secrets:
        logger.error("auth disabled: JWT_SECRET is not set on this server")
        raise HTTPException(status_code=503, detail="Accounts are not configured on the server yet. Please try again later.")


router = APIRouter(prefix=PREFIX, tags=["auth"], dependencies=[Depends(require_fetch_header), Depends(require_configured)])

# Shared across instances and restarts when REDIS_URL is set (config/cache.py).
login_ip = make_limiter("login_ip", 20, 60)
login_fail = make_limiter("login_fail", 5, 15 * 60)  # failed passwords per email: a 15-min lockout after 5
signup_ip = make_limiter("signup_ip", 5, 3600)
forgot_ip = make_limiter("forgot_ip", 5, 3600)
forgot_email = make_limiter("forgot_email", 3, 3600)
reset_ip = make_limiter("reset_ip", 10, 3600)
refresh_ip = make_limiter("refresh_ip", 60, 60)
_versions = SharedCache("tv", ttl=3600)  # user id -> token_version


# --- request bodies ---------------------------------------------------------------------------------------------

def _strong(v: str) -> str:
    if not any(c.isupper() for c in v) or all(c.isalnum() or c.isspace() for c in v):
        raise ValueError("needs an uppercase letter and a special character")
    return v


NewPassword = Annotated[str, Field(min_length=10, max_length=128), AfterValidator(_strong)]


class EmailBody(BaseModel):
    email: str = Field(max_length=254, pattern=EMAIL)

    @field_validator("email", mode="before")
    @classmethod
    def _norm(cls, v):
        return v.strip().lower() if isinstance(v, str) else v


class Login(EmailBody):
    password: str = Field(min_length=1, max_length=128)
    remember: bool = True


class GoogleLogin(BaseModel):
    credential: str = Field(min_length=10, max_length=4096)
    remember: bool = True


class Reset(BaseModel):
    token: str = Field(min_length=20, max_length=100)
    password: NewPassword


# --- helpers ----------------------------------------------------------------------------------------------------

@contextmanager
def _tx():
    """A pooled connection in one transaction; database outages become a 503 instead of a stack trace."""
    try:
        with connection() as conn:
            yield conn
    except psycopg.errors.UndefinedTable as e:
        logger.error(f"auth tables missing, run `python -m scripts.migrate` against DATABASE_URL: {e}")
        raise HTTPException(status_code=503, detail="Accounts are unavailable right now. Please try again shortly.")
    except (DatabaseUnavailable, PoolTimeout, psycopg.OperationalError) as e:
        logger.error(f"auth database unavailable: {e}")
        raise HTTPException(status_code=503, detail="Accounts are unavailable right now. Please try again shortly.")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ip(http: Request) -> str | None:
    try:
        return str(ipaddress.ip_address(_client_ip(http)))
    except ValueError:
        return None  # spoofed junk in X-Forwarded-For must not break the inet column


def _new_session(conn, user_id: int, remember: bool, http: Request, family: uuid.UUID | None = None,
                 family_expires: datetime | None = None) -> tuple[str, uuid.UUID, datetime, int]:
    """Insert one refresh token: (raw token, family, its expiry, row id). No family = a new login."""
    now = _now()
    family = family or uuid.uuid4()
    family_expires = family_expires or now + (REMEMBER_CAP if remember else SESSION_CAP)
    expires = min(now + IDLE, family_expires)
    raw, digest = sec.new_token()
    row_id = conn.execute(
        """insert into refresh_tokens (user_id, token_hash, family, remember, expires_at, family_expires_at, user_agent, ip)
           values (%s, %s, %s, %s, %s, %s, %s, %s) returning id""",
        (user_id, digest, family, remember, expires, family_expires,
         (http.headers.get("user-agent") or "")[:300], _ip(http))).fetchone()[0]
    return raw, family, expires, row_id


def _signed_in(user_id: int, email: str, version: int, raw: str, family: uuid.UUID, expires: datetime,
               remember: bool) -> JSONResponse:
    token, ttl = sec.issue_access(user_id, family, version)
    _versions.set(user_id, version)
    resp = JSONResponse({"access_token": token, "token_type": "bearer", "expires_in": ttl,
                         "user": {"id": user_id, "email": email}})
    resp.set_cookie(COOKIE, raw, path=PREFIX, httponly=True, secure=settings.production, samesite="strict",
                    max_age=int((expires - _now()).total_seconds()) if remember else None)  # None = session cookie
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _signed_out(status: int, detail: str) -> JSONResponse:
    resp = JSONResponse({"detail": detail}, status_code=status, headers=UNAUTHORIZED if status == 401 else None)
    resp.delete_cookie(COOKIE, path=PREFIX, httponly=True, secure=settings.production, samesite="strict")
    return resp


def _login_user(conn, user_id: int, remember: bool, http: Request):
    conn.execute("update users set last_login_at = now() where id = %s", (user_id,))
    conn.execute("delete from refresh_tokens where user_id = %s and expires_at < now()", (user_id,))  # housekeeping
    return _new_session(conn, user_id, remember, http)


def _token_version(user_id: int) -> int:
    v = _versions.get(user_id)
    if v is None:
        with _tx() as conn:
            row = conn.execute("select token_version from users where id = %s", (user_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="Please log in again.", headers=UNAUTHORIZED)
        v = row[0]
        _versions.set(user_id, v)
    return int(v)


_bearer = HTTPBearer(auto_error=False)


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict:
    """FastAPI dependency for protected routes: {id, sid} or 401."""
    if cred is None:
        raise HTTPException(status_code=401, detail="Please log in to continue.", headers=UNAUTHORIZED)
    try:
        claims = sec.verify_access(cred.credentials)
    except sec.InvalidToken:
        raise HTTPException(status_code=401, detail="Your session has expired. Please log in again.", headers=UNAUTHORIZED)
    user_id = int(claims["sub"])
    if int(claims["ver"]) != _token_version(user_id):  # logged out everywhere / password reset since it was issued
        raise HTTPException(status_code=401, detail="Your session has ended. Please log in again.", headers=UNAUTHORIZED)
    return {"id": user_id, "sid": claims["sid"]}


# --- routes -----------------------------------------------------------------------------------------------------

@router.post("/signup")
def signup(body: EmailBody, http: Request, tasks: BackgroundTasks):
    """Creates the account without a password; the emailed link sets one (/reset), so only the inbox's owner can log in."""
    if not signup_ip.allow(_client_ip(http)):
        raise HTTPException(status_code=429, detail="Too many sign-ups from this network. Try again later.")
    with _tx() as conn:
        conn.execute("insert into users (email) values (%s) on conflict (email) do nothing", (body.email,))
    if forgot_email.allow(body.email):
        tasks.add_task(_send_reset, body.email)
    # Same answer for a new and an existing email: don't reveal who has an account.
    return {"detail": "Check your inbox: we sent a link to confirm your email and set your password. It works for 30 minutes."}


@router.post("/login")
def login(body: Login, http: Request):
    if not login_ip.allow(_client_ip(http)):
        raise HTTPException(status_code=429, detail="Too many attempts. Please wait a minute.")
    if not login_fail.peek(body.email):
        raise HTTPException(status_code=429, detail="Too many failed attempts for this account. Try again in 15 minutes.")
    with _tx() as conn:
        user = conn.execute("select id, email, password_hash, token_version from users where email = %s",
                            (body.email,)).fetchone()
    ok, rehash = sec.verify_password(user[2] if user else None, body.password)  # same cost whether or not it exists
    if not ok:
        login_fail.allow(body.email)
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    login_fail.reset(body.email)
    with _tx() as conn:
        if rehash:
            conn.execute("update users set password_hash = %s where id = %s", (sec.hash_password(body.password), user[0]))
        raw, family, expires, _ = _login_user(conn, user[0], body.remember, http)
    logger.info(f"auth login user={user[0]}")
    return _signed_in(user[0], user[1], user[3], raw, family, expires, body.remember)


@router.post("/google")
def google(body: GoogleLogin, http: Request):
    if not login_ip.allow(_client_ip(http)):
        raise HTTPException(status_code=429, detail="Too many attempts. Please wait a minute.")
    try:
        g = sec.verify_google(body.credential)
    except sec.InvalidToken as e:
        logger.warning(f"auth google rejected: {e}")
        raise HTTPException(status_code=401, detail="Google sign-in failed. Please try again.")
    with _tx() as conn:
        user = conn.execute("select id, email, token_version from users where google_sub = %s", (g["sub"],)).fetchone()
        if user is None:
            found = conn.execute("select id, email, token_version, google_sub, password_hash from users where email = %s "
                                 "for update", (g["email"],)).fetchone()
            if found and found[3]:
                raise HTTPException(status_code=409, detail="This email is linked to a different Google account.")
            if found:
                # Linking Google to an existing email account. Accounts made before sign-up confirmed emails may have a
                # password set by someone else (pre-hijack): drop it and end its sessions. The owner can set one again
                # with "Forgot password", which proves they read this inbox.
                user = conn.execute(
                    "update users set google_sub = %s, password_hash = null, "
                    "token_version = token_version + (password_hash is not null)::int "
                    "where id = %s returning id, email, token_version", (g["sub"], found[0])).fetchone()
                if found[4]:
                    conn.execute("update refresh_tokens set revoked_at = now() where user_id = %s and revoked_at is null",
                                 (found[0],))
            else:
                user = conn.execute("insert into users (email, google_sub) values (%s, %s) returning id, email, token_version",
                                    (g["email"], g["sub"])).fetchone()
        raw, family, expires, _ = _login_user(conn, user[0], body.remember, http)
    logger.info(f"auth google user={user[0]}")
    return _signed_in(user[0], user[1], user[2], raw, family, expires, body.remember)


@router.post("/refresh")
def refresh(http: Request, rt: str | None = Cookie(None, alias=COOKIE)):
    if not refresh_ip.allow(_client_ip(http)):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait a minute.")
    if not rt or len(rt) > 100:
        return _signed_out(401, "Not signed in.")
    theft = False
    with _tx() as conn:
        # FOR UPDATE: two refreshes with one token run one after the other; the second sees the first's rotation.
        row = conn.execute(
            """select t.id, t.user_id, t.family, t.remember, t.expires_at, t.family_expires_at, t.revoked_at,
                      t.replaced_by, u.email, u.token_version
               from refresh_tokens t join users u on u.id = t.user_id
               where t.token_hash = %s for update of t""", (sec.token_hash(rt),)).fetchone()
        if row is None:
            return _signed_out(401, "Not signed in.")
        tid, user_id, family, remember, expires, family_expires, revoked, replaced_by, email, version = row
        now = _now()
        if revoked is not None and replaced_by is None:  # ended by logout, logout-all or a password reset
            return _signed_out(401, "Your session has ended. Please log in again.")
        if revoked is not None:
            alive = conn.execute("select 1 from refresh_tokens where family = %s and revoked_at is null "
                                 "and expires_at > now() limit 1", (family,)).fetchone()
            if not (now - revoked < GRACE and alive):
                # A rotated token came back: someone else holds a copy. End the whole login.
                conn.execute("update refresh_tokens set revoked_at = now() where family = %s and revoked_at is null",
                             (family,))
                theft = True
        elif expires <= now or family_expires <= now:
            return _signed_out(401, "Your session has expired. Please log in again.")
        if not theft:
            raw, _, new_expires, new_id = _new_session(conn, user_id, remember, http, family, family_expires)
            if revoked is None:
                conn.execute("update refresh_tokens set revoked_at = now(), replaced_by = %s where id = %s", (new_id, tid))
    if theft:  # after the commit, so the revocation sticks
        logger.warning(f"auth refresh token reuse: user={user_id} family={family} revoked")
        return _signed_out(401, "Your session has ended. Please log in again.")
    return _signed_in(user_id, email, version, raw, family, new_expires, remember)


@router.post("/logout")
def logout(rt: str | None = Cookie(None, alias=COOKIE)):
    """Ends this login (its whole token family). Works without an access token, so an expired tab can still log out."""
    if rt and len(rt) <= 100:
        with _tx() as conn:
            conn.execute("""update refresh_tokens set revoked_at = now() where revoked_at is null and family =
                            (select family from refresh_tokens where token_hash = %s)""", (sec.token_hash(rt),))
    return _signed_out(200, "Signed out.")


@router.post("/logout-all")
def logout_all(user: dict = Depends(current_user)):
    """Ends every login of this user and invalidates their live access tokens at once."""
    with _tx() as conn:
        version = conn.execute("update users set token_version = token_version + 1 where id = %s returning token_version",
                               (user["id"],)).fetchone()[0]
        conn.execute("update refresh_tokens set revoked_at = now() where user_id = %s and revoked_at is null", (user["id"],))
    _versions.set(user["id"], version)
    logger.info(f"auth logout-all user={user['id']}")
    return _signed_out(200, "Signed out everywhere.")


@router.get("/me")
def me(user: dict = Depends(current_user)):
    with _tx() as conn:
        row = conn.execute("select id, email, google_sub is not null, password_hash is not null from users where id = %s",
                           (user["id"],)).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="Please log in again.", headers=UNAUTHORIZED)
    return {"id": row[0], "email": row[1], "google": row[2], "password": row[3]}


def _send_reset(email: str):
    """Runs after the response, so /forgot takes the same time whether or not the account exists."""
    try:
        with _tx() as conn:
            user = conn.execute("select id, password_hash is null and google_sub is null from users where email = %s",
                                (email,)).fetchone()
            if user is None:
                return
            raw, digest = sec.new_token()
            conn.execute("delete from password_resets where user_id = %s", (user[0],))  # only the newest link works
            conn.execute("insert into password_resets (token_hash, user_id, expires_at) values (%s, %s, %s)",
                         (digest, user[0], _now() + RESET_TTL))
        send_reset_link(email, f"{settings.app_url}/reset?token={raw}", new=user[1])
        logger.info(f"auth reset link sent user={user[0]}")
    except Exception:
        logger.exception("auth reset email failed")


@router.post("/forgot")
def forgot(body: EmailBody, http: Request, tasks: BackgroundTasks):
    if not forgot_ip.allow(_client_ip(http)):
        raise HTTPException(status_code=429, detail="Too many requests. Try again later.")
    if forgot_email.allow(body.email):
        tasks.add_task(_send_reset, body.email)
    return {"detail": "If an account exists for that email, a reset link is on its way."}  # same answer either way


@router.post("/reset")
def reset(body: Reset, http: Request):
    if not reset_ip.allow(_client_ip(http)):
        raise HTTPException(status_code=429, detail="Too many attempts. Try again later.")
    password_hash = sec.hash_password(body.password)
    digest = sec.token_hash(body.token)
    with _tx() as conn:
        used = conn.execute("update password_resets set used_at = now() where token_hash = %s and used_at is null "
                            "and expires_at > now() returning user_id", (digest,)).fetchone()
        if used is not None:
            version = conn.execute("update users set password_hash = %s, token_version = token_version + 1 where id = %s "
                                   "returning token_version", (password_hash, used[0])).fetchone()[0]
            conn.execute("update refresh_tokens set revoked_at = now() where user_id = %s and revoked_at is null", (used[0],))
            conn.execute("delete from password_resets where user_id = %s and token_hash <> %s", (used[0], digest))
    if used is None:
        raise HTTPException(status_code=400, detail="This reset link is invalid or has expired. Request a new one.")
    _versions.set(used[0], version)
    logger.info(f"auth password reset user={used[0]}")
    return {"detail": "Password updated. Log in with your new password."}
