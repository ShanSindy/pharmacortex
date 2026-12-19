"""PostgreSQL itself enforces at most one active model version per name (migration 0004), and promote/rollback keep working with it.
Real PostgreSQL, synthetic rows; every family uses a unique name."""
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from pharmacortex.api import db
from pharmacortex.api import models as m

pytestmark = pytest.mark.usefixtures("client")   # points `db` at the disposable pharmacortex_test database
ROOT = Path(__file__).resolve().parent.parent
BODY = {"note": "database invariant promotion", "override_gate": True}


def _family(statuses: list[str], name: str | None = None) -> tuple[str, list[int]]:
    name = name or f"inv_{uuid.uuid4().hex[:8]}"
    with db.session() as s:
        base = s.execute(text("select coalesce(max(version), 0) from model_versions where name = :n"), {"n": name}).scalar_one()
        rows = [m.ModelVersion(name=name, version=base + i + 1, status=st, fingerprint=f"f{i}", config={}, metrics={}, provenance={}, created_by="test")
                for i, st in enumerate(statuses)]
        s.add_all(rows); s.commit()
        return name, [r.id for r in rows]


def _statuses(name: str) -> dict[int, str]:
    with db.session() as s:
        return {r[0]: r[1] for r in s.execute(text("select id, status from model_versions where name = :n"), {"n": name})}


def test_postgres_rejects_a_second_active_version_of_the_same_name():
    name, _ = _family(["active"])
    with db.session() as s:
        s.add(m.ModelVersion(name=name, version=2, status="active", fingerprint="x", config={}, metrics={}, provenance={}, created_by="test"))
        with pytest.raises(IntegrityError, match="uq_model_one_active"):
            s.commit()


def test_other_names_and_non_active_statuses_are_unaffected():
    _family(["active"]); _family(["active"])                                  # different names may each have one active version
    name, ids = _family(["candidate", "candidate", "retired", "retired", "rejected", "active"])
    assert sorted(_statuses(name).values()) == ["active", "candidate", "candidate", "rejected", "retired", "retired"]


@pytest.mark.parametrize("order", [["candidate", "active"], ["active", "candidate"]], ids=["candidate-id-lower", "candidate-id-higher"])
def test_promotion_works_whichever_id_is_lower(client, tokens, order):
    name, ids = _family(order)
    cand, act = ids[order.index("candidate")], ids[order.index("active")]
    r = client.post(f"/models/{cand}/promote", headers=tokens["adam"], json=BODY)
    assert r.status_code == 200, r.text
    assert _statuses(name) == {cand: "active", act: "retired"}


@pytest.mark.parametrize("order", [["retired", "active"], ["active", "retired"]], ids=["retired-id-lower", "retired-id-higher"])
def test_rollback_works_whichever_id_is_lower(client, tokens, order):
    name, ids = _family(order)
    old, cur = ids[order.index("retired")], ids[order.index("active")]
    r = client.post(f"/models/{old}/rollback", headers=tokens["adam"])
    assert r.status_code == 200, r.text
    assert _statuses(name) == {old: "active", cur: "retired"}


def test_a_failed_transaction_restores_the_original_active_version():
    name, (old, cand) = _family(["active", "candidate"])
    with db.session() as s:
        s.execute(text("update model_versions set status = 'retired' where id = :i"), {"i": old}); s.flush()
        with pytest.raises(RuntimeError):                                      # failure after the retire step, before the activation
            raise RuntimeError("simulated failure")
        s.rollback()
    assert _statuses(name) == {old: "active", cand: "candidate"}
    with db.session() as s:
        with pytest.raises(IntegrityError, match="uq_model_one_active"):       # activating first, while the old version is still active
            s.execute(text("update model_versions set status = 'active' where id = :i"), {"i": cand}); s.commit()
        s.rollback()
    assert _statuses(name) == {old: "active", cand: "candidate"}


def _alembic(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, capture_output=True, text=True)


@pytest.fixture
def at_0003(migration_url):
    """Take the shared test database to revision 0003 (drops only the index) and always restore it to head."""
    assert _alembic("downgrade", "0003").returncode == 0
    eng = create_engine(migration_url)
    created: list[str] = []
    try:
        yield eng, created
    finally:
        with eng.begin() as c:
            for n in created:
                c.execute(text("delete from model_versions where name = :n"), {"n": n})
        assert _alembic("upgrade", "head").returncode == 0
        eng.dispose()


def _insert(eng, created, name, statuses):
    created.append(name)
    with eng.begin() as c:
        for i, st in enumerate(statuses):
            c.execute(text("insert into model_versions (name, version, status, fingerprint, config, metrics, provenance, created_by) "
                           "values (:n, :v, :s, 'f', '{}', '{}', '{}', 'test')"), {"n": name, "v": i + 1, "s": st})


def _index_exists(eng) -> bool:
    with eng.connect() as c:
        return bool(c.execute(text("select 1 from pg_indexes where indexname = 'uq_model_one_active'")).scalar())


def test_migration_applies_with_valid_existing_rows_and_keeps_them(at_0003):
    eng, created = at_0003
    name = f"mig_{uuid.uuid4().hex[:8]}"
    _insert(eng, created, name, ["retired", "active", "candidate"])
    assert not _index_exists(eng)
    r = _alembic("upgrade", "head")
    assert r.returncode == 0, r.stderr[-800:]
    assert _index_exists(eng)
    with eng.connect() as c:
        assert sorted(x[0] for x in c.execute(text("select status from model_versions where name = :n"), {"n": name})) == ["active", "candidate", "retired"]


def test_migration_refuses_duplicate_active_rows_without_touching_data(at_0003):
    eng, created = at_0003
    name = f"mig_{uuid.uuid4().hex[:8]}"
    _insert(eng, created, name, ["active", "active", "retired"])
    r = _alembic("upgrade", "head")
    assert r.returncode != 0 and "duplicates exist" in r.stderr and name in r.stderr and "No data was changed" in r.stderr
    assert not _index_exists(eng)
    with eng.connect() as c:
        assert sorted(x[0] for x in c.execute(text("select status from model_versions where name = :n"), {"n": name})) == ["active", "active", "retired"]
        assert c.execute(text("select version_num from alembic_version")).scalar_one() == "0003"
