"""Configuration: environment first, then the git-ignored project secrets folder. No secret has a hard-coded default."""
from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[3]
SECRETS = ROOT / ".local" / "secrets"


def _file_secret(name: str) -> str:
    """Local development: generated once into the git-ignored .local/secrets. Containers: read from PHARMACORTEX_SECRETS_DIR
    (e.g. /run/secrets), where a missing file is an error; secrets are never generated into a mounted directory."""
    mounted = os.environ.get("PHARMACORTEX_SECRETS_DIR")
    if mounted:
        f = Path(mounted) / name
        if not f.is_file():
            raise RuntimeError(f"secret {name!r} not found in PHARMACORTEX_SECRETS_DIR")
        return f.read_text().strip()
    SECRETS.mkdir(parents=True, exist_ok=True)
    f = SECRETS / name
    if not f.exists():
        f.write_text(secrets.token_urlsafe(32))
    return f.read_text().strip()


@lru_cache
def database_url() -> str:
    if url := os.environ.get("PHARMACORTEX_DATABASE_URL"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    pw = quote(_file_secret("db_app_password"), safe="")
    host, port = os.environ.get("PHARMACORTEX_DB_HOST", "127.0.0.1"), os.environ.get("PHARMACORTEX_DB_PORT", "54329")
    return f"postgresql+psycopg://pharmacortex_app:{pw}@{host}:{port}/pharmacortex"


APP_ROLE = "pharmacortex_app"   # fixed name, as in deploy/initdb/roles.psql


def migration_database_url() -> str:
    """Migrations run as the schema owner (`pharmacortex_owner`), never as the runtime role: the runtime role owns nothing,
    so it cannot alter, disable or drop the audit protection. Not cached: only Alembic reads it, once per run."""
    if url := os.environ.get("PHARMACORTEX_MIGRATION_DATABASE_URL"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    pw = quote(_file_secret("db_owner_password"), safe="")
    host, port = os.environ.get("PHARMACORTEX_DB_HOST", "127.0.0.1"), os.environ.get("PHARMACORTEX_DB_PORT", "54329")
    return f"postgresql+psycopg://pharmacortex_owner:{pw}@{host}:{port}/pharmacortex"


@lru_cache
def jwt_secret() -> str:
    return os.environ.get("PHARMACORTEX_JWT_SECRET") or _file_secret("jwt_secret")


ACCESS_TOKEN_MINUTES = int(os.environ.get("PHARMACORTEX_TOKEN_MINUTES", "30"))
MAX_PAGE_SIZE = 200
