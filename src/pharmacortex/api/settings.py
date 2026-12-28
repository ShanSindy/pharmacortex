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
    return private_secret(SECRETS, name, 32)


def private_secret(folder: Path, name: str, nbytes: int) -> str:
    """Read a generated secret, creating it once if absent or empty. On POSIX the folder is 0700 and the file 0600.
    The value is written to a private temporary file and hard-linked into place: the link is atomic and never replaces an
    existing file, so concurrent first use yields one complete value and a reader never sees a partly written one.
    An existing file with wider permissions is tightened, not replaced. On Windows the user-profile ACL protects the folder."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    f = folder / name
    if not (f.is_file() and f.read_text().strip()):
        tmp = folder / f".{name}.{secrets.token_hex(8)}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as out:
            out.write(secrets.token_urlsafe(nbytes)); out.flush(); os.fsync(out.fileno())
        try:
            if f.is_file() and not f.read_text().strip():
                f.unlink(missing_ok=True)   # left empty by a crash in an older version
            os.link(tmp, f)
        except FileExistsError:
            pass                            # another process won; use its value
        finally:
            tmp.unlink()
    if os.name == "posix":
        folder.chmod(0o700)
        f.chmod(0o600)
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


def assistant_llm_enabled() -> bool:
    """The local language model is experimental and optional: the application calls it only when the operator sets PHARMACORTEX_ASSISTANT_LLM=on. Anything else,
    including unset, leaves it off and the assistant answers with the labelled deterministic summary."""
    return os.environ.get("PHARMACORTEX_ASSISTANT_LLM", "").strip().lower() == "on"


ACCESS_TOKEN_MINUTES = int(os.environ.get("PHARMACORTEX_TOKEN_MINUTES", "30"))
MAX_PAGE_SIZE = 200
