"""Operational verification drill on synthetic data in disposable databases of the project-local PostgreSQL (never the operational `pharmacortex` database).

    python experiments/operational_drill.py [--out docs/results/operational_drill.json]

Steps, each recorded as pass/fail with evidence: migration upgrade one revision at a time and the downgrade path back to base; head schema; seeded synthetic data;
recommendation generation with persisted readiness snapshots; review with concurrent reviewers (exactly one wins); audit append-only enforcement for the runtime and
owner roles; the one-active-model-version-per-name constraint; backup (pg_dump custom format) and restore into a NEW database with identical row counts, identical
recommendation/readiness content and identical audit rows, the migration revision preserved, and the append-only protection still active in the restored copy;
refusal to restore over an existing database or to drop the operational database. Both scratch databases are dropped at the end. It starts the project-local
PostgreSQL if it is not running and leaves it as it found it (it does not stop it)."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src"))
import dev_db  # noqa: E402


def require_scratch(name: str) -> str:
    """Destructive steps (migration downgrade, tamper probes, drops) may only ever touch a disposable database named pharmacortex_test[_suffix]; anything else, including the operational database, is refused."""
    if not dev_db.is_test_database(name) or name in dev_db.PROTECTED:
        raise SystemExit(f"refusing to use {name!r}: scratch databases must be named pharmacortex_test[_suffix]")
    return name

RESULTS: list[dict] = []


def step(name: str, ok: bool, evidence) -> bool:
    RESULTS.append({"step": name, "ok": bool(ok), "evidence": evidence})
    print(("PASS " if ok else "FAIL ") + name + " :: " + str(evidence)[:200])
    return bool(ok)


def alembic(*args: str, env: dict) -> subprocess.CompletedProcess:
    quiet = 0x08000000 if sys.platform == "win32" else 0
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, env=env, capture_output=True, text=True, creationflags=quiet)


def psql(db: str, sql: str) -> str:
    base, env = dev_db._admin(db)
    return dev_db.run("psql", *base, "-t", "-A", "-c", sql, env=env).stdout.strip()


def revisions() -> list[str]:
    return sorted(p.name.split("_")[0] for p in (ROOT / "migrations" / "versions").glob("0*.py"))


def table_counts(db: str) -> dict[str, int]:
    tables = psql(db, "select tablename from pg_tables where schemaname='public' order by 1").split()
    return {t: int(psql(db, f"select count(*) from {t}")) for t in tables}


def fingerprint(db: str, query: str) -> str:
    return hashlib.sha256(psql(db, query).encode()).hexdigest()[:16]


def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default="docs/results/operational_drill.json"); a = ap.parse_args()
    was_running = dev_db.running()
    dev_db.start()
    src = f"pharmacortex_test_drill{uuid.uuid4().hex[:8]}"
    dst = f"pharmacortex_test_drillrestore{uuid.uuid4().hex[:6]}"
    require_scratch(src)
    require_scratch(dst)
    dev_db.ensure_database(src)
    env = {**os.environ, "PHARMACORTEX_DATABASE_URL": dev_db.uri(src), "PHARMACORTEX_MIGRATION_DATABASE_URL": dev_db.uri(src, owner=True)}
    os.environ.update({k: env[k] for k in ("PHARMACORTEX_DATABASE_URL", "PHARMACORTEX_MIGRATION_DATABASE_URL")})
    revs = revisions()
    try:
        # 1. stepwise upgrade, then stepwise downgrade to base (supported downgrade behaviour), then upgrade to head
        ups = [alembic("upgrade", "+1", env=env).returncode for _ in revs]
        step("upgrade one revision at a time to head", all(r == 0 for r in ups), {"revisions": revs, "return_codes": ups})
        cur = alembic("current", env=env).stdout
        step("database is at the newest revision", revs[-1] in cur, cur.strip()[:80])
        downs = []
        for _ in revs:
            r = alembic("downgrade", "-1", env=env)
            downs.append({"rc": r.returncode, "err": (r.stderr.strip().splitlines() or [""])[-1][:120] if r.returncode else ""})
        step("downgrade one revision at a time to base", all(d["rc"] == 0 for d in downs), downs)
        step("upgrade to head again after a full downgrade", alembic("upgrade", "head", env=env).returncode == 0, "head")

        # 2. application against the scratch database
        from fastapi.testclient import TestClient

        from pharmacortex.api import db, repo, security
        from pharmacortex.api import models as m
        from pharmacortex.api.main import create_app
        from pharmacortex.synth import generate
        with db.session() as s:
            repo.import_dataset(s, generate(seed=5, n_meds=6, days=300, slow_movers=2))
            for name, role in (("vera", "viewer"), ("ana", "analyst"), ("ana2", "analyst")):
                s.add(m.User(username=name, password_hash=security.hash_password(f"{name}-drill-password-123"), role=role))
            s.commit()
        app = create_app()
        client = TestClient(app, raise_server_exceptions=False)
        hdr = {n: {"Authorization": "Bearer " + client.post("/auth/login", json={"username": n, "password": f"{n}-drill-password-123"}).json()["access_token"]} for n in ("vera", "ana", "ana2")}
        gen = client.post("/recommendations/generate", headers=hdr["ana"])
        step("recommendation generation", gen.status_code == 200, {"status": gen.status_code})
        items = client.get("/recommendations?status=pending", headers=hdr["vera"]).json()["items"]
        statuses = sorted({i["readiness"]["status"] for i in items})
        step("every stored recommendation carries a readiness snapshot status", bool(items) and all(i["readiness"]["status"] in ("assessed", "not_assessed") for i in items), {"n": len(items), "statuses": statuses})

        # 3. concurrent reviewers: exactly one wins
        target = items[0]["id"]
        codes: list[int] = []
        def review(who: str) -> None:
            c = TestClient(app, raise_server_exceptions=False)
            codes.append(c.post(f"/recommendations/{target}/review", headers=hdr[who], json={"decision": "accepted", "note": f"by {who}"}).status_code)
        threads = [threading.Thread(target=review, args=("ana" if i % 2 else "ana2",)) for i in range(8)]
        [t.start() for t in threads]; [t.join() for t in threads]
        n_audit = int(psql(src, f"select count(*) from audit_log where action='recommendation.review' and entity_id='{target}'"))
        step("concurrent reviews: one 200, the rest 409, one audit row", sorted(codes) == [200] + [409] * 7 and n_audit == 1, {"codes": sorted(codes), "audit_rows": n_audit})
        viewer = client.post(f"/recommendations/{items[1]['id']}/review", headers=hdr["vera"], json={"decision": "accepted", "note": "x"}).status_code
        step("a viewer cannot review (403) and the item stays pending", viewer == 403 and psql(src, f"select status from recommendations where id={items[1]['id']}") == "pending", viewer)

        # 4. audit append-only for both roles
        from sqlalchemy import create_engine, text
        from sqlalchemy.exc import DBAPIError
        outcomes = {}
        for role, url in (("runtime", dev_db.uri(src)), ("owner", dev_db.uri(src, owner=True))):
            eng = create_engine(url)
            for verb, sql in (("update", "update audit_log set username='tamper' where id=(select min(id) from audit_log)"), ("delete", "delete from audit_log where id=(select min(id) from audit_log)")):
                try:
                    with eng.begin() as c:
                        c.execute(text(sql))
                    outcomes[f"{role}_{verb}"] = "ALLOWED"
                except DBAPIError:
                    outcomes[f"{role}_{verb}"] = "refused"
            eng.dispose()
        step("audit log rows cannot be updated or deleted (runtime and owner role)", set(outcomes.values()) == {"refused"}, outcomes)

        # 5. model registry: one active version per name
        try:
            with db.session() as s:
                for v in (1, 2):
                    s.add(m.ModelVersion(name="drill_router", version=v, status="active", config={}, metrics={}))
                s.commit()
            reg = "ALLOWED"
        except Exception as e:    # noqa: BLE001
            reg = "refused: " + type(e).__name__
        step("a second active model version of the same name is refused", reg.startswith("refused"), reg)

        # 6. backup and restore into a NEW database
        before = table_counts(src)
        sig = {"recommendations": fingerprint(src, "select id, location_id, med_id, advised_qty, status, rationale::text from recommendations order by id"),
               "audit": fingerprint(src, "select id, action, entity, entity_id, outcome from audit_log order by id"),
               "users": fingerprint(src, "select username, role from users order by 1")}
        dump = dev_db.backup(src)
        step("backup written", dump.exists() and dump.stat().st_size > 0, {"bytes": dump.stat().st_size})
        dev_db.restore(dump, dst)
        after = table_counts(dst)
        step("restored row counts equal the source for every table", before == after, {"tables": len(before), "rows": sum(before.values()), "diff": {k: [before[k], after.get(k)] for k in before if before[k] != after.get(k)}})
        sig2 = {"recommendations": fingerprint(dst, "select id, location_id, med_id, advised_qty, status, rationale::text from recommendations order by id"),
                "audit": fingerprint(dst, "select id, action, entity, entity_id, outcome from audit_log order by id"),
                "users": fingerprint(dst, "select username, role from users order by 1")}
        step("restored recommendations (with readiness snapshots), audit rows and users are identical", sig == sig2, {"source": sig, "restored": sig2})
        step("migration revision preserved in the restored copy", psql(src, "select version_num from alembic_version") == psql(dst, "select version_num from alembic_version"), psql(dst, "select version_num from alembic_version"))
        eng = create_engine(dev_db.uri(dst, owner=True))
        try:
            with eng.begin() as c:
                c.execute(text("delete from audit_log where id=(select min(id) from audit_log)"))
            prot = "ALLOWED"
        except DBAPIError:
            prot = "refused"
        eng.dispose()
        step("append-only protection survives the restore", prot == "refused", prot)
        try:
            dev_db.restore(dump, src); over = "ALLOWED"
        except SystemExit:
            over = "refused"
        try:
            dev_db.drop_database(dev_db.DB); drop = "ALLOWED"
        except SystemExit:
            drop = "refused"
        step("restore over an existing database and dropping the operational database are refused", over == drop == "refused", {"restore_over": over, "drop_operational": drop})
        dump.unlink(missing_ok=True)
    finally:
        db_mod = sys.modules.get("pharmacortex.api.db")
        if db_mod is not None and hasattr(db_mod, "engine"):
            try:
                db_mod.engine().dispose()
            except Exception:    # noqa: BLE001
                pass
        for name in (src, dst):
            try:
                dev_db.drop_test_database(name)
            except SystemExit:
                pass
        if not was_running:
            pass                                                             # left running on purpose: the caller owns stopping it
    res = {"role": "operational drill on synthetic data in disposable databases", "platform": sys.platform, "revisions": revs, "steps": RESULTS,
           "all_passed": all(r["ok"] for r in RESULTS), "scratch_databases_dropped": [n for n in (src, dst) if not psql("postgres", f"select 1 from pg_database where datname='{n}'")]}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1, default=str) + "\n", encoding="utf-8")
    print("ALL PASSED" if res["all_passed"] else "FAILURES")
    return 0 if res["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
