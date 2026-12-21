"""Password hashing (argon2id), short-lived JWT access tokens, role checks."""
from __future__ import annotations

import datetime as dt
import os
import threading

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from . import settings

_ph = PasswordHasher()
DUMMY_HASH = _ph.hash("not-a-real-password")  # verified when the user does not exist, to keep timing similar
RANK = {"viewer": 1, "analyst": 2, "admin": 3}
MIN_PASSWORD_LENGTH = 12


def hash_password(pw: str) -> str:
    if len(pw) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must have at least {MIN_PASSWORD_LENGTH} characters")
    return _ph.hash(pw)


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return _ph.verify(hashed, pw)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def create_token(username: str, role: str, minutes: int | None = None) -> str:
    now = dt.datetime.now(dt.UTC)
    payload = {"sub": username, "role": role, "iat": now, "exp": now + dt.timedelta(minutes=minutes or settings.ACCESS_TOKEN_MINUTES), "iss": "pharmacortex"}
    return jwt.encode(payload, settings.jwt_secret(), algorithm="HS256")


def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret(), algorithms=["HS256"], issuer="pharmacortex", options={"require": ["exp", "sub", "iss"]})


# ---- bounded password work -------------------------------------------------------------------------------------------------------------------------------
# Argon2id is deliberately expensive (CPU and about 64 MiB each). Login runs it outside any database transaction, so what bounds the work is this limit,
# not the connection pool. A request that cannot get a slot within the wait answers 503 (busy), which says nothing about any account.
class VerifierBusy(Exception):
    """No password-verification slot became free in time."""


def _slots() -> int:
    raw = os.environ.get("PHARMACORTEX_AUTH_VERIFY_CONCURRENCY", "")
    n = int(raw) if raw.strip() else min(4, os.cpu_count() or 2)
    if not 1 <= n <= 64:
        raise RuntimeError("PHARMACORTEX_AUTH_VERIFY_CONCURRENCY must be between 1 and 64")
    return n


_VERIFY_SLOTS = threading.BoundedSemaphore(_slots())
VERIFY_WAIT_S = 10.0


def verify_bounded(pw: str, hashed: str) -> tuple[bool, str | None]:
    """Verify `pw` against `hashed` within the concurrency bound. Returns (ok, upgraded_hash): upgraded_hash is a fresh hash of `pw` when the stored one used
    weaker or different parameters than the current ones (computed here, outside any lock; None otherwise). Never relaxes the parameters."""
    if not _VERIFY_SLOTS.acquire(timeout=VERIFY_WAIT_S):
        raise VerifierBusy
    try:
        ok = verify_password(pw, hashed)
        try:
            upgrade = _ph.hash(pw) if ok and _ph.check_needs_rehash(hashed) else None
        except InvalidHashError:
            upgrade = None
        return ok, upgrade
    finally:
        _VERIFY_SLOTS.release()
