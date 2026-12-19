"""Project-local PostgreSQL 16 for development (loopback only, SCRAM auth, own data dir/port/role/secret).
Binaries come from the pinned `pixeltable-pgserver` wheel. Not shared with any other project.
Roles: `pharmacortex_owner` owns the schema and runs migrations; `pharmacortex_app` is the runtime role and owns nothing
(tools/db_roles.py). Usage: python tools/dev_db.py start|stop|status|uri
       python tools/dev_db.py backup [db]                  -> .local/backups/<db>-<UTC timestamp>.dump (custom format)
       python tools/dev_db.py restore <dump> <new_db>      -> restores into a NEW database only (refuses existing names)
Secrets live in .local/secrets (git-ignored)."""
import datetime as dt
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

import pixeltable_pgserver

from pharmacortex.api.settings import private_secret

ROOT = Path(__file__).resolve().parent.parent
BIN = Path(pixeltable_pgserver.__file__).parent / "pginstall" / "bin"
DATA = ROOT / ".local" / "pg16"
SECRETS = ROOT / ".local" / "secrets"
PORT = 54329
DB, ROLE, OWNER = "pharmacortex", "pharmacortex_app", "pharmacortex_owner"


def exe_path(name: str, platform: str = sys.platform) -> Path:
    return BIN / (f"{name}.exe" if platform == "win32" else name)


def detach_kwargs(platform: str = sys.platform) -> dict:
    """Keep the server running after this script exits: its own process group and a hidden console of its own on Windows, a new session
    elsewhere. Not DETACHED_PROCESS: a process without a console makes every console program it starts (pg_ctl -> postgres.exe) open a new
    visible window (measured on Windows 11), and a visible console can be closed by the user, which stops the server."""
    return {"creationflags": 0x200 | 0x08000000} if platform == "win32" else {"start_new_session": True}   # NEW_PROCESS_GROUP | NO_WINDOW


def quiet_kwargs(platform: str = sys.platform) -> dict:
    """For short-lived console children (initdb, psql, pg_dump...): no console window on Windows, output still captured by the caller."""
    return {"creationflags": 0x08000000} if platform == "win32" else {}   # CREATE_NO_WINDOW


def pg_env(password: str, platform: str = sys.platform) -> dict:
    """Minimal environment for the PostgreSQL client tools: the password plus what the platform needs to start a process."""
    if platform == "win32":
        return {"PGPASSWORD": password, "SYSTEMROOT": os.environ.get("SYSTEMROOT", "C:\\Windows")}
    return {"PGPASSWORD": password, "PATH": os.environ.get("PATH", "/usr/bin:/bin")}


def run(exe: str, *args: str, check: bool = True, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([str(exe_path(exe)), *args], check=check, capture_output=True, text=True, env=env, **quiet_kwargs())


def secret(name: str) -> str:
    return private_secret(SECRETS, name, 24)


def running() -> bool:
    return DATA.exists() and run("pg_ctl", "status", "-D", str(DATA), check=False).returncode == 0


def uri(db: str = DB, owner: bool = False) -> str:
    role, pw = (OWNER, "db_owner_password") if owner else (ROLE, "db_app_password")
    return f"postgresql://{role}:{secret(pw)}@127.0.0.1:{PORT}/{db}"


def start() -> None:
    if not DATA.exists():
        pw = SECRETS / "pg_superuser.pw"
        secret("pg_superuser.pw")
        run("initdb", "-D", str(DATA), "-U", "pharmacortex_admin", "--auth=scram-sha-256", f"--pwfile={pw}", "-E", "UTF8")
    if not running():
        log = ROOT / ".local" / "pg16.log"
        subprocess.Popen([str(exe_path("pg_ctl")), "start", "-D", str(DATA), "-w", "-l", str(log), "-o", f"-h 127.0.0.1 -p {PORT} -c listen_addresses=127.0.0.1"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detach_kwargs()).wait(timeout=60)
    ensure_database(DB)


def ensure_database(db: str) -> None:
    """Create `db` if missing, then (re)provision the owner and runtime roles in it (idempotent)."""
    import db_roles
    db = _name(db)
    if not _exists(db):
        base, env = _admin()
        run("psql", *base, "-q", "-c", f"create database {db}", env=env)
    db_roles.provision("127.0.0.1", PORT, "pharmacortex_admin", db, secret("db_owner_password"), secret("db_app_password"),
                       pg_env(secret("pg_superuser.pw")))


PROTECTED = {DB, "postgres", "template0", "template1"}
TEST_DB_PATTERN = re.compile(r"^pharmacortex_test(_[a-z0-9]{1,24})?$")   # the only names tests may use or this tool may drop


def is_test_database(name: str) -> bool:
    return bool(TEST_DB_PATTERN.fullmatch(name))


def test_database_name(root: Path = ROOT, env: "os._Environ[str] | dict" = os.environ) -> str:
    """Disposable database for the backend tests of one checkout. The primary checkout keeps `pharmacortex_test` (what CI uses); a linked
    git worktree (its `.git` is a file) gets `pharmacortex_test_<8 hex of its path>`, so checkouts on different migration revisions never
    share a schema. PHARMACORTEX_TEST_DB_NAME overrides it, e.g. for two sessions in one checkout; it must match TEST_DB_PATTERN."""
    if explicit := env.get("PHARMACORTEX_TEST_DB_NAME"):
        if not is_test_database(explicit):
            raise SystemExit(f"PHARMACORTEX_TEST_DB_NAME={explicit!r} is not a test database name (pharmacortex_test or pharmacortex_test_<a-z0-9>)")
        return explicit
    if (root / ".git").is_dir():
        return "pharmacortex_test"
    return f"pharmacortex_test_{hashlib.sha1(str(root.resolve()).lower().encode()).hexdigest()[:8]}"


def assert_test_database_url(url: str) -> None:
    """Refuse to run the (destructive) test migrations against anything that is not named like a test database."""
    from sqlalchemy.engine import make_url
    name = make_url(url).database or ""
    if not is_test_database(name):
        raise SystemExit(f"refusing to use database {name!r} for tests: test databases are named pharmacortex_test[_suffix]")


def _admin(db: str = "postgres") -> tuple[list[str], dict]:
    env = pg_env(secret("pg_superuser.pw"))
    return ["-h", "127.0.0.1", "-p", str(PORT), "-U", "pharmacortex_admin", "-d", db], env


def _exists(db: str) -> bool:
    base, env = _admin()
    return bool(run("psql", *base, "-t", "-A", "-c", f"select 1 from pg_database where datname='{db}'", env=env).stdout.strip())


def _name(db: str) -> str:
    if not db.replace("_", "").isalnum():
        raise SystemExit(f"invalid database name {db!r}")
    return db


def backup(db: str = DB, out: Path | None = None) -> Path:
    """Consistent logical backup (pg_dump custom format; includes roles' object ownership but not role passwords)."""
    db = _name(db)
    out = out or ROOT / ".local" / "backups" / f"{db}-{dt.datetime.now(dt.UTC):%Y%m%dT%H%M%SZ}.dump"
    out.parent.mkdir(parents=True, exist_ok=True)
    base, env = _admin(db)
    run("pg_dump", *base, "-Fc", "-f", str(out), env=env)
    return out


def restore(dump: Path, target: str) -> None:
    """Restore into a NEW database owned by the schema owner; the dump's grants give the runtime role its privileges again.
    Never overwrites: existing names are refused."""
    target = _name(target)
    if target in PROTECTED or _exists(target):
        raise SystemExit(f"refusing to restore into existing or protected database {target!r}; choose a new name")
    ensure_database(target)
    tb, env = _admin(target)
    run("pg_restore", *tb, "--no-owner", f"--role={OWNER}", "--exit-on-error", str(dump), env=env)


def drop_test_database(target: str) -> None:
    """Drop a test database by name; anything that is not a pharmacortex_test[_suffix] database is refused before connecting."""
    if not is_test_database(target):
        raise SystemExit(f"refusing to drop {target!r}: not a test database")
    drop_database(target)


def drop_database(target: str) -> None:
    """Drop a scratch database (used after restore checks). The live database and system databases are refused."""
    target = _name(target)
    if target in PROTECTED:
        raise SystemExit(f"refusing to drop protected database {target!r}")
    base, env = _admin()
    run("psql", *base, "-q", "-c", f"drop database if exists {target}", env=env)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "start":
        start(); print(f"started: 127.0.0.1:{PORT} db={DB} runtime role={ROLE} owner role={OWNER}")
    elif cmd == "stop":
        run("pg_ctl", "stop", "-D", str(DATA), "-m", "fast", check=False); print("stopped")
    elif cmd == "backup":
        print("backup written:", backup(sys.argv[2] if len(sys.argv) > 2 else DB))
    elif cmd == "restore":
        restore(Path(sys.argv[2]), sys.argv[3]); print("restored into", sys.argv[3])
    elif cmd == "test-db-name":
        print(test_database_name())
    elif cmd == "drop-test-db":
        drop_test_database(sys.argv[2]); print("dropped", sys.argv[2])
    elif cmd == "uri":
        print(uri())
    else:
        print("running" if running() else "stopped")
