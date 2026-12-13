"""Password hashing (argon2id), short-lived JWT access tokens, role checks."""
from __future__ import annotations

import datetime as dt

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
