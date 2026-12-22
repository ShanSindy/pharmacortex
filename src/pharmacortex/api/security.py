"""Password hashing (argon2id), short-lived JWT access tokens, role checks."""
from __future__ import annotations

import datetime as dt
import os
import threading

import jwt
from argon2 import PasswordHasher, extract_parameters
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from . import settings
from .throttle import UNPARSED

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
# not the connection pool. A request that cannot get a slot answers 503 (busy), which says nothing about any account. One source may hold only a few
# slots at once, and a request over that cap is refused immediately (it parks no thread), so a single address cannot starve everyone else.
class VerifierBusy(Exception):
    """No password-verification slot is available to this request."""


def _env_int(name: str, default: int, lo: int, hi: int) -> int:
    raw = os.environ.get(name, "")
    n = int(raw) if raw.strip() else default
    if not lo <= n <= hi:
        raise RuntimeError(f"{name} must be between {lo} and {hi}")
    return n


_VERIFY_SLOTS = threading.BoundedSemaphore(_env_int("PHARMACORTEX_AUTH_VERIFY_CONCURRENCY", min(4, os.cpu_count() or 2), 1, 64))
SOURCE_INFLIGHT_MAX = _env_int("PHARMACORTEX_AUTH_SOURCE_INFLIGHT", 2, 1, 64)
VERIFY_WAIT_S = 2.0
_inflight: dict[str, int] = {}
_inflight_lock = threading.Lock()


def needs_upgrade(hashed: str) -> bool:
    """True only if the stored hash is weaker than the current parameters on some dimension and stronger on none. A stronger or mixed hash is left alone:
    a rehash must never lower any cost parameter. (argon2-cffi's own check_needs_rehash also fires for stronger hashes, so it is not used.)"""
    try:
        p = extract_parameters(hashed)
    except (InvalidHashError, ValueError):
        return False
    pairs = [(p.time_cost, _ph.time_cost), (p.memory_cost, _ph.memory_cost), (p.parallelism, _ph.parallelism), (p.hash_len, _ph.hash_len), (p.salt_len, _ph.salt_len)]
    return any(a < b for a, b in pairs) and not any(a > b for a, b in pairs)


def upgraded_hash(pw: str) -> str:
    """A hash of `pw` with the current parameters, computed inside the verification bound (call only after the login was decided)."""
    if not _VERIFY_SLOTS.acquire(timeout=VERIFY_WAIT_S):
        raise VerifierBusy
    try:
        return _ph.hash(pw)
    finally:
        _VERIFY_SLOTS.release()


def verify_bounded(pw: str, hashed: str, source: str = "") -> tuple[bool, bool]:
    """Verify `pw` against `hashed` within the global bound and the per-source in-flight cap. Returns (ok, stored_hash_needs_upgrade). Exactly one Argon2
    run happens here whatever the outcome, so timing does not reveal a correct password; any rehash is done by the caller after the decision."""
    capped = source not in ("", UNPARSED)      # peers without a usable address share one bucket (proxy without trusted-proxy config, Unix socket): a per-source cap would let one client block everyone, so only the global bound applies
    if capped:
        with _inflight_lock:
            if _inflight.get(source, 0) >= SOURCE_INFLIGHT_MAX:
                raise VerifierBusy
            _inflight[source] = _inflight.get(source, 0) + 1
    try:
        if not _VERIFY_SLOTS.acquire(timeout=VERIFY_WAIT_S):
            raise VerifierBusy
        try:
            ok = verify_password(pw, hashed)
        finally:
            _VERIFY_SLOTS.release()
        return ok, ok and needs_upgrade(hashed)
    finally:
        if capped:
            with _inflight_lock:
                _inflight[source] -= 1
                if not _inflight[source]:
                    del _inflight[source]
