"""Accounts without extra dependencies: PBKDF2-SHA256 password hashes and HMAC-signed, expiring bearer tokens."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from pathlib import Path

ITERATIONS = 240_000
TOKEN_TTL = 7 * 24 * 3600
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")


def valid_email(email: str) -> bool:
    return bool(_EMAIL.match(email)) and len(email) <= 254


def hash_password(password: str, iterations: int = ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iters, salt, digest = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        calc = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iters))
        return hmac.compare_digest(calc.hex(), digest)
    except (ValueError, TypeError):
        return False


def load_secret(data_dir: Path) -> bytes:
    """SECRET_KEY from the environment, else a random key persisted next to the database (mode 600)."""
    env = os.getenv("SECRET_KEY")
    if env:
        return env.encode()
    path = data_dir / "secret.key"
    if not path.exists():
        data_dir.mkdir(parents=True, exist_ok=True)
        path.write_bytes(secrets.token_bytes(32))
        path.chmod(0o600)
    return path.read_bytes()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_token(email: str, secret: bytes, ttl: int = TOKEN_TTL, now: float | None = None) -> str:
    payload = _b64(json.dumps({"sub": email, "exp": int((now or time.time()) + ttl)}).encode())
    sig = _b64(hmac.new(secret, payload.encode(), hashlib.sha256).digest())
    return f"v1.{payload}.{sig}"


def read_token(token: str, secret: bytes, now: float | None = None) -> str | None:
    try:
        version, payload, sig = token.split(".")
        good = _b64(hmac.new(secret, payload.encode(), hashlib.sha256).digest())
        if version != "v1" or not hmac.compare_digest(sig, good):
            return None
        data = json.loads(_unb64(payload))
        return data["sub"] if data["exp"] > (now or time.time()) else None
    except (ValueError, KeyError, TypeError):
        return None
