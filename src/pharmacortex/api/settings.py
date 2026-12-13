"""Configuration: environment first, then the git-ignored project secrets folder. No secret has a hard-coded default."""
from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SECRETS = ROOT / ".local" / "secrets"


def _file_secret(name: str) -> str:
    SECRETS.mkdir(parents=True, exist_ok=True)
    f = SECRETS / name
    if not f.exists():
        f.write_text(secrets.token_urlsafe(32))
    return f.read_text().strip()


@lru_cache
def database_url() -> str:
    if url := os.environ.get("PHARMACORTEX_DATABASE_URL"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    pw = _file_secret("db_app_password")
    return f"postgresql+psycopg://pharmacortex_app:{pw}@127.0.0.1:54329/pharmacortex"


@lru_cache
def jwt_secret() -> str:
    return os.environ.get("PHARMACORTEX_JWT_SECRET") or _file_secret("jwt_secret")


ACCESS_TOKEN_MINUTES = int(os.environ.get("PHARMACORTEX_TOKEN_MINUTES", "30"))
MAX_PAGE_SIZE = 200
