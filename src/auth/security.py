# src/auth/security.py: password hashing, access tokens (JWT), opaque refresh/reset tokens, Google ID tokens.
# No I/O except Google's public keys; the routes in src/auth/routes.py do the database work.
import hashlib
import secrets
import threading
import time
import uuid

import requests
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from jose import jwt
from jose.exceptions import JOSEError

from config.settings import settings

ISSUER, AUDIENCE = "finsight", "finsight-api"
ACCESS_TTL = 15 * 60  # seconds
LEEWAY = 30           # clock skew allowed when checking exp

# Argon2id with OWASP's minimum (19 MiB, t=2, p=1). The library default is 64 MiB per hash, which a few
# concurrent logins would turn into an OOM on Render's 512 MB; the semaphore caps that at 2 x 19 MiB.
_hasher = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)
_hash_slots = threading.BoundedSemaphore(2)
_DUMMY = _hasher.hash(secrets.token_urlsafe(16))  # verified for unknown emails, so timing doesn't reveal them


def hash_password(password: str) -> str:
    with _hash_slots:
        return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> tuple[bool, bool]:
    """(ok, needs_rehash). A missing hash (unknown user or Google-only account) costs the same as a wrong one."""
    with _hash_slots:
        try:
            _hasher.verify(stored or _DUMMY, password)
        except (VerificationError, InvalidHashError):
            return False, False
    if stored is None:
        return False, False
    return True, _hasher.check_needs_rehash(stored)


# --- Access tokens: short-lived HS256 JWTs, checked without a database hit -------------------------------------

_dev_secret = secrets.token_urlsafe(32)


def _secrets() -> list[str]:
    if settings.jwt_secrets:
        return settings.jwt_secrets
    if settings.production:
        raise RuntimeError("JWT_SECRET is not set")
    return [_dev_secret]  # dev only: tokens die on restart


def _kid(secret: str) -> str:
    """Key id in the JWT header: names the secret without revealing it, so verification picks the right one."""
    return hashlib.sha256(secret.encode()).hexdigest()[:12]


def issue_access(user_id: int, session: uuid.UUID | str, version: int) -> tuple[str, int]:
    """(token, expires_in seconds)."""
    now = int(time.time())
    secret = _secrets()[0]
    claims = {"iss": ISSUER, "aud": AUDIENCE, "sub": str(user_id), "iat": now, "nbf": now, "exp": now + ACCESS_TTL,
              "jti": secrets.token_urlsafe(12), "sid": str(session), "ver": version}
    return jwt.encode(claims, secret, algorithm="HS256", headers={"kid": _kid(secret)}), ACCESS_TTL


class InvalidToken(Exception):
    pass


def verify_access(token: str) -> dict:
    """Claims of a valid access token, else InvalidToken. Checks signature, kid, iss, aud, exp/nbf (30 s leeway)."""
    try:
        kid = jwt.get_unverified_header(token).get("kid")
        secret = next((s for s in _secrets() if _kid(s) == kid), None)
        if secret is None:
            raise InvalidToken("unknown key")
        claims = jwt.decode(token, secret, algorithms=["HS256"], audience=AUDIENCE, issuer=ISSUER,
                            options={"leeway": LEEWAY, "require_exp": True, "require_sub": True})
        int(claims["sub"]), int(claims["ver"])
        return claims
    except (JOSEError, KeyError, ValueError, TypeError) as e:
        raise InvalidToken(str(e)) from e


# --- Opaque tokens (refresh cookie, reset link): random, only their sha256 is stored ----------------------------

def new_token() -> tuple[str, bytes]:
    """(raw token for the client, sha256 digest for the database)."""
    raw = secrets.token_urlsafe(32)
    return raw, token_hash(raw)


def token_hash(raw: str) -> bytes:
    # sha256 (not argon2) is right here: the token already has 256 bits of entropy, so there's nothing to brute-force.
    return hashlib.sha256(raw.encode()).digest()


# --- Google sign-in: verify the ID token the Google Identity Services button returns ---------------------------

GOOGLE_CERTS = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")
_jwks: dict = {"keys": None, "at": 0.0}


def _google_keys(force: bool = False) -> dict:
    if force or not _jwks["keys"] or time.time() - _jwks["at"] > 3600:
        r = requests.get(GOOGLE_CERTS, timeout=5)
        r.raise_for_status()
        _jwks.update(keys=r.json(), at=time.time())
    return _jwks["keys"]


def verify_google(credential: str) -> dict:
    """{sub, email} of a valid Google ID token for our client id with a verified email, else InvalidToken."""
    if not settings.google_client_id:
        raise InvalidToken("Google sign-in is not configured")
    kid = None
    try:
        kid = jwt.get_unverified_header(credential).get("kid")
        keys = _google_keys()
        if kid not in {k.get("kid") for k in keys.get("keys", [])}:
            keys = _google_keys(force=True)  # Google rotated its keys since we cached them
        claims = jwt.decode(credential, keys, algorithms=["RS256"], audience=settings.google_client_id,
                            issuer=GOOGLE_ISSUERS, options={"leeway": LEEWAY, "verify_at_hash": False})
    except (JOSEError, requests.RequestException, ValueError) as e:
        raise InvalidToken(f"google token rejected (kid={kid}): {e}") from e
    if claims.get("email_verified") not in (True, "true") or not claims.get("email") or not claims.get("sub"):
        raise InvalidToken("google email not verified")
    return {"sub": str(claims["sub"]), "email": str(claims["email"]).lower()}
