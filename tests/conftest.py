"""API tests run against a REAL project-local PostgreSQL (separate database `pharmacortex_test`), never mocks."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
# A test that forgets the database fixtures must fail to connect, not reach the operational database: until `api_env` replaces it,
# the runtime URL points at an unreachable sentinel.
os.environ["PHARMACORTEX_DATABASE_URL"] = "postgresql://pharmacortex_app:unset@127.0.0.1:9/pharmacortex_test_unconfigured"


@pytest.fixture(scope="session")
def api_env():
    """Uses PHARMACORTEX_TEST_DATABASE_URL (runtime role) and PHARMACORTEX_TEST_MIGRATION_DATABASE_URL (schema owner) when
    set (CI: a disposable PostgreSQL service container provisioned by tools/db_roles.py); otherwise starts the project-local
    dev PostgreSQL and creates and provisions this checkout's test database (`dev_db.test_database_name()`: `pharmacortex_test`,
    or a per-worktree name). Both URLs must name a test database. Returns the runtime URL."""
    import dev_db
    if url := os.environ.get("PHARMACORTEX_TEST_DATABASE_URL"):
        mig = os.environ.get("PHARMACORTEX_TEST_MIGRATION_DATABASE_URL")
        if not mig:
            pytest.fail("set PHARMACORTEX_TEST_MIGRATION_DATABASE_URL (schema owner role) with PHARMACORTEX_TEST_DATABASE_URL")
        dev_db.assert_test_database_url(url)
        dev_db.assert_test_database_url(mig)
    else:
        name = dev_db.test_database_name()
        dev_db.start()
        dev_db.ensure_database(name)
        url, mig = dev_db.uri(name), dev_db.uri(name, owner=True)
    os.environ["PHARMACORTEX_DATABASE_URL"] = url
    os.environ["PHARMACORTEX_MIGRATION_DATABASE_URL"] = mig
    _migrate_fresh()
    return url


@pytest.fixture(scope="session")
def migration_url(api_env):
    return os.environ["PHARMACORTEX_MIGRATION_DATABASE_URL"]


def _migrate_fresh() -> None:
    quiet = 0x08000000 if sys.platform == "win32" else 0   # CREATE_NO_WINDOW: no console window per migration run
    subprocess.run([sys.executable, "-m", "alembic", "downgrade", "base"], cwd=ROOT, check=True, capture_output=True, creationflags=quiet)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, check=True, capture_output=True, creationflags=quiet)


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


@pytest.fixture(autouse=True)
def _wide_source_inflight_cap(monkeypatch):
    """The test client is one source, and concurrency tests start many logins from it; the per-source in-flight cap is tested explicitly where it matters."""
    from pharmacortex.api import security
    monkeypatch.setattr(security, "SOURCE_INFLIGHT_MAX", 64)


@pytest.fixture(autouse=True)
def _fresh_login_throttle(request):
    """Every test starts with an empty per-source failure table: the test client is one source, so counters from earlier tests would otherwise block it."""
    if "client" in request.fixturenames:
        from sqlalchemy import text

        from pharmacortex.api import db
        request.getfixturevalue("client")
        with db.session() as s:
            s.execute(text("delete from auth_throttle"))
            s.commit()
    yield
