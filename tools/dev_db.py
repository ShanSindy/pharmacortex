"""Project-local PostgreSQL 16 for development (loopback only, SCRAM auth, own data dir/port/role/secret).
Binaries come from the pinned `pixeltable-pgserver` wheel. Not shared with any other project.
Usage: python tools/dev_db.py start|stop|status|uri
       python tools/dev_db.py backup [db]                  -> .local/backups/<db>-<UTC timestamp>.dump (custom format)
       python tools/dev_db.py restore <dump> <new_db>      -> restores into a NEW database only (refuses existing names)
Secrets live in .local/secrets (git-ignored)."""
import datetime as dt
import secrets
import subprocess
import sys
from pathlib import Path

import pixeltable_pgserver

ROOT = Path(__file__).resolve().parent.parent
BIN = Path(pixeltable_pgserver.__file__).parent / "pginstall" / "bin"
DATA = ROOT / ".local" / "pg16"
SECRETS = ROOT / ".local" / "secrets"
PORT = 54329
DB, ROLE = "pharmacortex", "pharmacortex_app"


def run(exe: str, *args: str, check: bool = True, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([str(BIN / f"{exe}.exe"), *args], check=check, capture_output=True, text=True, env=env)


def secret(name: str) -> str:
    SECRETS.mkdir(parents=True, exist_ok=True)
    f = SECRETS / name
    if not f.exists():
        f.write_text(secrets.token_urlsafe(24))
    return f.read_text().strip()


def running() -> bool:
    return DATA.exists() and run("pg_ctl", "status", "-D", str(DATA), check=False).returncode == 0


def uri() -> str:
    return f"postgresql://{ROLE}:{secret('db_app_password')}@127.0.0.1:{PORT}/{DB}"


def start() -> None:
    if not DATA.exists():
        pw = SECRETS / "pg_superuser.pw"
        secret("pg_superuser.pw")
        run("initdb", "-D", str(DATA), "-U", "pharmacortex_admin", "--auth=scram-sha-256", f"--pwfile={pw}", "-E", "UTF8")
    if not running():
        log = ROOT / ".local" / "pg16.log"
        subprocess.Popen([str(BIN / "pg_ctl.exe"), "start", "-D", str(DATA), "-w", "-l", str(log), "-o", f"-h 127.0.0.1 -p {PORT} -c listen_addresses=127.0.0.1"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS).wait(timeout=60)
    env = {"PGPASSWORD": secret("pg_superuser.pw"), "SYSTEMROOT": "C:\\Windows"}
    base = ["-h", "127.0.0.1", "-p", str(PORT), "-U", "pharmacortex_admin", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-q", "-t", "-A"]
    have = run("psql", *base, "-c", f"select 1 from pg_roles where rolname='{ROLE}'", env=env).stdout.strip()
    if not have:
        run("psql", *base, "-c", f"create role {ROLE} login password '{secret('db_app_password')}' nosuperuser nocreatedb nocreaterole", env=env)
    if not run("psql", *base, "-c", f"select 1 from pg_database where datname='{DB}'", env=env).stdout.strip():
        run("psql", *base, "-c", f"create database {DB} owner {ROLE}", env=env)


PROTECTED = {DB, "postgres", "template0", "template1"}


def _admin(db: str = "postgres") -> tuple[list[str], dict]:
    env = {"PGPASSWORD": secret("pg_superuser.pw"), "SYSTEMROOT": "C:\\Windows"}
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
    """Restore into a NEW database owned by the application role. Never overwrites: existing names are refused."""
    target = _name(target)
    if target in PROTECTED or _exists(target):
        raise SystemExit(f"refusing to restore into existing or protected database {target!r}; choose a new name")
    base, env = _admin()
    run("psql", *base, "-q", "-c", f"create database {target} owner {ROLE}", env=env)
    tb, _ = _admin(target)
    run("pg_restore", *tb, "--no-owner", f"--role={ROLE}", "--exit-on-error", str(dump), env=env)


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
        start(); print(f"started: 127.0.0.1:{PORT} db={DB} role={ROLE}")
    elif cmd == "stop":
        run("pg_ctl", "stop", "-D", str(DATA), "-m", "fast", check=False); print("stopped")
    elif cmd == "backup":
        print("backup written:", backup(sys.argv[2] if len(sys.argv) > 2 else DB))
    elif cmd == "restore":
        restore(Path(sys.argv[2]), sys.argv[3]); print("restored into", sys.argv[3])
    elif cmd == "uri":
        print(uri())
    else:
        print("running" if running() else "stopped")
