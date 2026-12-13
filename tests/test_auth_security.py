# tests/test_auth_security.py: hashing and token checks. Offline (Google's keys are stubbed).
import time

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jose import jwk, jwt

from config.settings import settings
from src.auth import security as sec


def test_password_hash_roundtrip():
    h = sec.hash_password("correct horse battery")
    assert h.startswith("$argon2id$") and "m=19456,t=2,p=1" in h
    assert sec.verify_password(h, "correct horse battery") == (True, False)
    assert sec.verify_password(h, "wrong") == (False, False)
    assert sec.verify_password(None, "anything") == (False, False)  # unknown user: still costs one verify
    assert sec.verify_password("not-a-hash", "x") == (False, False)


def test_access_token_claims_and_rejections():
    settings.jwt_secrets = ["s1-" + "a" * 40]
    tok, ttl = sec.issue_access(42, "fam", 3)
    c = sec.verify_access(tok)
    assert (c["sub"], c["sid"], c["ver"], ttl) == ("42", "fam", 3, 900) and c["aud"] == "finsight-api"

    head, body, sig = tok.split(".")
    for bad in (tok + "x", f"{head}.{body}.{sig[::-1]}", "garbage", ""):
        try:
            sec.verify_access(bad)
            raise AssertionError(bad)
        except sec.InvalidToken:
            pass

    now = int(time.time())
    base = {"iss": sec.ISSUER, "aud": sec.AUDIENCE, "sub": "1", "iat": now, "exp": now + 60, "sid": "f", "ver": 0}
    secret = settings.jwt_secrets[0]
    kid = {"kid": sec._kid(secret)}
    for bad in ({"aud": "other"}, {"iss": "evil"}, {"exp": now - 31}):
        t = jwt.encode({**base, **bad}, secret, algorithm="HS256", headers=kid)
        try:
            sec.verify_access(t)
            raise AssertionError(bad)
        except sec.InvalidToken:
            pass
    assert sec.verify_access(jwt.encode({**base, "exp": now - 10}, secret, algorithm="HS256", headers=kid))  # 30 s leeway
    try:  # algorithm confusion: only HS256 is accepted
        sec.verify_access(jwt.encode(base, secret, algorithm="HS384", headers=kid))
        raise AssertionError("HS384 accepted")
    except sec.InvalidToken:
        pass


def test_secret_rotation():
    settings.jwt_secrets = ["old-" + "b" * 40]
    old = sec.issue_access(1, "f", 0)[0]
    settings.jwt_secrets = ["new-" + "c" * 40, "old-" + "b" * 40]
    assert sec.verify_access(old)["sub"] == "1"  # still valid during rotation
    assert jwt.get_unverified_header(sec.issue_access(1, "f", 0)[0])["kid"] == sec._kid("new-" + "c" * 40)
    settings.jwt_secrets = ["new-" + "c" * 40]
    try:
        sec.verify_access(old)
        raise AssertionError("retired secret accepted")
    except sec.InvalidToken:
        pass


def test_opaque_tokens():
    raw, digest = sec.new_token()
    assert len(raw) >= 43 and sec.token_hash(raw) == digest and len(digest) == 32
    assert sec.new_token()[0] != raw


def _google(claims: dict, key, kid="k1"):
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return jwt.encode(claims, pem.decode(), algorithm="RS256", headers={"kid": kid})


def test_google_id_token():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    jwks = {"keys": [{**jwk.construct(pub.decode(), "RS256").to_dict(), "kid": "k1", "use": "sig"}]}
    real = sec._google_keys
    sec._google_keys = lambda force=False: jwks
    settings.google_client_id = "client-1"
    now = int(time.time())
    ok = {"iss": "https://accounts.google.com", "aud": "client-1", "sub": "g-123", "email": "A@Example.com",
          "email_verified": True, "iat": now, "exp": now + 300}
    try:
        assert sec.verify_google(_google(ok, key)) == {"sub": "g-123", "email": "a@example.com"}
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        for bad, signer in (({"aud": "someone-else"}, key), ({"iss": "evil.com"}, key), ({"exp": now - 100}, key),
                            ({"email_verified": False}, key), ({}, other)):
            try:
                sec.verify_google(_google({**ok, **bad}, signer))
                raise AssertionError(bad)
            except sec.InvalidToken:
                pass
    finally:
        sec._google_keys = real
        settings.google_client_id = ""


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("auth security: all checks passed")
