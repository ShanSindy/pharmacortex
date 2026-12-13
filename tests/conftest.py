"""API tests run against a REAL project-local PostgreSQL (separate database `pharmacortex_test`), never mocks."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))


@pytest.fixture(scope="session")
def api_env():
    """Uses PHARMACORTEX_TEST_DATABASE_URL when set (CI: a disposable PostgreSQL service container); otherwise starts the
    project-local dev PostgreSQL and creates the `pharmacortex_test` database."""
    if url := os.environ.get("PHARMACORTEX_TEST_DATABASE_URL"):
        os.environ["PHARMACORTEX_DATABASE_URL"] = url
        _migrate_fresh()
        return url
    import dev_db
    dev_db.start()
    env = {"PGPASSWORD": dev_db.secret("pg_superuser.pw"), "SYSTEMROOT": "C:\\Windows"}
    base = ["-h", "127.0.0.1", "-p", str(dev_db.PORT), "-U", "pharmacortex_admin", "-d", "postgres", "-q", "-t", "-A"]
    if not dev_db.run("psql", *base, "-c", "select 1 from pg_database where datname='pharmacortex_test'", env=env).stdout.strip():
        dev_db.run("psql", *base, "-c", f"create database pharmacortex_test owner {dev_db.ROLE}", env=env)
    url = f"postgresql://{dev_db.ROLE}:{dev_db.secret('db_app_password')}@127.0.0.1:{dev_db.PORT}/pharmacortex_test"
    os.environ["PHARMACORTEX_DATABASE_URL"] = url
    _migrate_fresh()
    return url


def _migrate_fresh() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "downgrade", "base"], cwd=ROOT, check=True, capture_output=True)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, check=True, capture_output=True)


@pytest.fixture(scope="session")
def client(api_env):
    from fastapi.testclient import TestClient

    from pharmacortex.api import db, repo, security
    from pharmacortex.api import models as m
    from pharmacortex.api.main import create_app
    from pharmacortex.synth import generate
    with db.session() as s:
        repo.import_dataset(s, generate(seed=5, n_meds=6, days=300, slow_movers=2))
        for name, role in (("vera", "viewer"), ("ana", "analyst"), ("adam", "admin")):
            s.add(m.User(username=name, password_hash=security.hash_password(f"{name}-test-password-123"), role=role))
        s.commit()
    return TestClient(create_app(), raise_server_exceptions=False)


@pytest.fixture(scope="session")
def tokens(client):
    out = {}
    for name in ("vera", "ana", "adam"):
        r = client.post("/auth/login", json={"username": name, "password": f"{name}-test-password-123"})
        assert r.status_code == 200, r.text
        out[name] = {"Authorization": f"Bearer {r.json()['access_token']}"}
    return out
