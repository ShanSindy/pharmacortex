import jwt
import pytest

from pharmacortex.api import settings


def test_health_needs_no_auth_but_data_routes_do(client):
    assert client.get("/health").json()["status"] == "ok"
    for path in ("/overview", "/medications", "/forecast/LOC-A/MED-001", "/models", "/audit"):
        r = client.get(path)
        assert r.status_code == 401 and r.json()["error"]["code"] == 401


def test_login_failures_are_generic_and_lock_the_account(client):
    r1 = client.post("/auth/login", json={"username": "nobody", "password": "x" * 12})
    r2 = client.post("/auth/login", json={"username": "vera", "password": "wrong-password-1"})
    assert r1.status_code == r2.status_code == 401 and r1.json() == r2.json()
    from pharmacortex.api import db, security
    from pharmacortex.api import models as m
    with db.session() as s:
        s.add(m.User(username="locky", password_hash=security.hash_password("locky-test-password-1"), role="viewer")); s.commit()
    for _ in range(5):
        client.post("/auth/login", json={"username": "locky", "password": "bad-password-123"})
    assert client.post("/auth/login", json={"username": "locky", "password": "locky-test-password-1"}).status_code == 401   # a locked account answers like a wrong password


def test_tampered_expired_and_wrong_issuer_tokens_are_rejected(client):
    from pharmacortex.api import security
    good = security.create_token("vera", "viewer")
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {good}"}).status_code == 200
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {good[:-3]}abc"}).status_code == 401
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {security.create_token('vera', 'viewer', minutes=-5)}"}).status_code == 401
    forged = jwt.encode({"sub": "vera", "role": "admin", "iss": "pharmacortex", "exp": 9999999999}, "wrong-secret-wrong-secret-wrong-secret", algorithm="HS256")
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    none_alg = jwt.encode({"sub": "vera", "iss": "pharmacortex", "exp": 9999999999}, "", algorithm="none")
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {none_alg}"}).status_code == 401


def test_role_comes_from_the_database_not_the_token(client):
    from pharmacortex.api import security
    escalated = security.create_token("vera", "admin")           # token claims admin, DB says viewer
    assert client.get("/audit", headers={"Authorization": f"Bearer {escalated}"}).status_code == 403


def test_viewer_cannot_use_analyst_or_admin_routes(client, tokens):
    h = tokens["vera"]
    assert client.get("/audit", headers=h).status_code == 403
    assert client.post("/recommendations/generate", headers=h).status_code == 403
    assert client.post("/models", headers=h, json={"config": {}}).status_code == 403
    assert client.get("/overview", headers=h).status_code == 200


def test_pagination_is_bounded_and_filters_work(client, tokens):
    h = tokens["vera"]
    assert client.get("/medications?page_size=1000", headers=h).status_code == 422
    r = client.get("/medications?page_size=3&page=2", headers=h).json()
    assert r["page"] == 2 and len(r["items"]) == 3 and r["total"] == 8
    assert all(i["category"] == "specialty" for i in client.get("/medications?category=specialty", headers=h).json()["items"])
    assert client.get("/medications?q=%25%27%3B--", headers=h).status_code == 200        # injection-looking input is inert


def test_forecast_returns_interval_history_units_and_limits(client, tokens):
    r = client.get("/forecast/LOC-A/MED-001", headers=tokens["vera"]).json()
    assert r["interval_80"][0] <= r["forecast"] <= r["interval_80"][1] and r["unit"] and len(r["history"]) == 90 and r["limitations"]
    assert client.get("/forecast/LOC-A/NOPE", headers=tokens["vera"]).status_code == 404


def test_risks_and_overview_are_consistent(client, tokens):
    h = tokens["vera"]
    ov = client.get("/overview", headers=h).json()
    so = client.get("/risks/stockout?min_p=0.15&limit=200", headers=h).json()["items"]
    assert ov["stockout_alerts"] == len(so) and all(i["p_stockout_7d"] >= 0.15 for i in so)


def test_recommendation_review_flow_is_advisory_and_audited(client, tokens):
    assert client.post("/recommendations/generate", headers=tokens["ana"]).status_code == 200
    items = client.get("/recommendations", headers=tokens["vera"]).json()
    assert items["advisory_only"] is True
    if items["items"]:
        rid = items["items"][0]["id"]
        assert client.post(f"/recommendations/{rid}/review", headers=tokens["vera"], json={"decision": "accepted", "note": "ok ok"}).status_code == 403
        assert client.post(f"/recommendations/{rid}/review", headers=tokens["ana"], json={"decision": "accepted", "note": "x"}).status_code == 422
        r = client.post(f"/recommendations/{rid}/review", headers=tokens["ana"], json={"decision": "accepted", "note": "reviewed by buyer"})
        assert r.status_code == 200 and "no order is placed" in r.json()["note"]
        assert client.post(f"/recommendations/{rid}/review", headers=tokens["ana"], json={"decision": "rejected", "note": "again again"}).status_code == 409
    actions = {a["action"] for a in client.get("/audit?limit=200", headers=tokens["adam"]).json()["items"]}
    assert "recommendations.generate" in actions and "login" in actions


def test_concurrent_review_cannot_overwrite_a_recorded_decision(client, tokens):
    """A decision committed by another analyst while a review request is in flight must produce 409, not a silent overwrite."""
    import datetime as dt
    import threading
    import time

    from sqlalchemy import select, text

    from pharmacortex.api import db
    from pharmacortex.api import models as m
    with db.session() as s:
        rec = m.Recommendation(as_of=dt.date(2000, 1, 1), location_id=s.scalar(select(m.Location.location_id).limit(1)),
                               med_id=s.scalar(select(m.Medication.med_id).limit(1)), advised_qty=10, rationale={})
        s.add(rec); s.commit()
        rid = rec.id
    first = db.session()
    out: dict = {}
    try:
        locked = first.get(m.Recommendation, rid, with_for_update=True)
        locked.status, locked.reviewed_by, locked.review_note = "rejected", "other-analyst", "decided first"
        first.flush()
        t = threading.Thread(target=lambda: out.update(r=client.post(f"/recommendations/{rid}/review", headers=tokens["ana"],
                                                                     json={"decision": "accepted", "note": "decided second"})))
        t.start()
        # Commit only once PostgreSQL reports a backend waiting on a lock, i.e. the request really is blocked behind the first decision.
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            with db.session() as probe:
                if probe.execute(text("select count(*) from pg_stat_activity where wait_event_type = 'Lock' and datname = current_database()")).scalar():
                    break
            time.sleep(0.05)
        else:
            pytest.fail("review request never blocked on the row lock")
        first.commit()
        t.join(20)
        assert not t.is_alive()
    finally:
        first.rollback(); first.close()
    assert out["r"].status_code == 409, out["r"].text
    with db.session() as s:
        row = s.get(m.Recommendation, rid)
        assert (row.status, row.reviewed_by, row.review_note) == ("rejected", "other-analyst", "decided first")


def test_model_registration_rejects_unsafe_configs_and_gates_promotion(client, tokens):
    bad = {"schema": "pharmacortex.router/v1", "routes": {"x": {"method": "os.system"}}, "fallback": {"method": "ma28"}}
    assert client.post("/models", headers=tokens["adam"], json={"config": bad}).status_code == 422
    cfg = {"schema": "pharmacortex.router/v1", "horizon_days": 7, "routes": {}, "fallback": {"method": "ma28", "z_lo": -1.2, "z_hi": 1.2}, "fingerprint": "t1",
           "metrics": {"test_WAPE": 0.3, "test_ma28_WAPE": 0.2, "test_interval_coverage": 0.5, "interval_nominal": 0.8, "test_bias": 0.0}}
    mid = client.post("/models", headers=tokens["adam"], json={"config": cfg}).json()["id"]
    denied = client.post(f"/models/{mid}/promote", headers=tokens["adam"], json={"note": "trying to promote a worse model"})
    assert denied.status_code == 422 and denied.json()["error"]["message"]["gate"]["passed"] is False
    ok = client.post(f"/models/{mid}/promote", headers=tokens["adam"], json={"note": "explicit audited override for test", "override_gate": True})
    assert ok.status_code == 200 and client.get("/forecast/LOC-A/MED-001", headers=tokens["vera"]).json()["model_version_id"] == mid
    assert any(a["action"] == "model.promote" and a["outcome"] == "denied" for a in client.get("/audit?limit=200", headers=tokens["adam"]).json()["items"])


def test_security_headers_and_no_open_cors(client):
    r = client.get("/health", headers={"Origin": "https://evil.example"})
    assert r.headers["x-content-type-options"] == "nosniff" and "access-control-allow-origin" not in r.headers


def test_secrets_are_not_hardcoded():
    assert "pharmacortex_app:" not in open(settings.__file__, encoding="utf8").read().split("def database_url")[0]


@pytest.mark.parametrize("path", ["/forecast/LOC-A/MED-001", "/demand/LOC-A/MED-001"])
def test_unknown_paths_do_not_leak_internals(client, tokens, path):
    r = client.get(path.replace("MED-001", "../../etc/passwd"), headers=tokens["vera"])
    assert r.status_code in (404, 422) and "Traceback" not in r.text


def test_assistant_endpoint_falls_back_when_model_is_down_and_is_audited(client, tokens, monkeypatch):
    from pharmacortex import llm
    monkeypatch.setattr(llm, "HOST", "http://127.0.0.1:9")            # nothing listens here: simulates Ollama being down
    r = client.post("/assistant/ask", headers=tokens["vera"], json={"question": "Which items risk a stockout?"})
    body = r.json()
    assert r.status_code == 200 and body["ai_generated"] is False and body["fallback_reason"] and body["disclaimer"]
    assert client.post("/assistant/ask", headers={}, json={"question": "x y z"}).status_code == 401
    assert client.post("/assistant/ask", headers=tokens["vera"], json={"question": "ok", "location": "LOC-Z; DROP"}).status_code == 422
    assert client.post("/assistant/ask", headers=tokens["vera"], json={"question": "x" * 600}).status_code == 422
    assert any(a["action"] == "assistant.ask" and a["outcome"] == "fallback" for a in client.get("/audit?limit=100", headers=tokens["adam"]).json()["items"])


def test_locations_list_for_selectors(client, tokens):
    r = client.get("/locations", headers=tokens["vera"])
    assert r.status_code == 200 and [i["location_id"] for i in r.json()["items"]] == ["LOC-A", "LOC-B", "LOC-C"]


def test_evaluation_summary_reports_committed_results_with_limitations(client, tokens):
    r = client.get("/evaluation/summary", headers=tokens["vera"])
    assert r.status_code == 200
    body = r.json()
    assert body["forecast"]["horizon_7"]["test_wape"]["ma28"] > 0
    assert body["stockout"]["probabilistic"]["test"]["precision"] < 0.5          # weakness is reported, not hidden
    assert body["assistant"]["runs"] > 0 and "correct" in body["assistant"]["overall"]
    assert len(body["limitations"]) >= 3 and all(isinstance(x, str) for x in body["limitations"])


def test_combined_server_serves_api_under_prefix_and_spa_with_strict_csp(api_env, client):
    from fastapi.testclient import TestClient

    from pharmacortex.server import create_server
    c = TestClient(create_server(), raise_server_exceptions=False)
    assert c.get("/api/health").json()["status"] == "ok"
    assert c.get("/api/overview").status_code == 401
    page = c.get("/")
    if page.status_code == 200:                                                  # only when the frontend has been built
        csp = page.headers["content-security-policy"]
        assert "script-src 'self'" in csp and "unsafe-eval" not in csp and "frame-ancestors 'none'" in csp
        assert c.get("/inventory").status_code == 200                           # SPA deep link falls back to index.html


def test_stockout_simulation_is_computed_once_per_loaded_snapshot(client, tokens, monkeypatch):
    """The Monte Carlo stockout estimate is deterministic for a snapshot, so repeated requests must reuse it; a data refresh must recompute."""
    from pharmacortex.api import db, services
    calls = []
    from pharmacortex import risk_prob
    real = risk_prob._compute_stockout_probability       # the memo now lives inside risk_prob.stockout_probability, so count actual computations
    monkeypatch.setattr(risk_prob, "_compute_stockout_probability", lambda snap, loc, med, *a, **k: calls.append((loc, med)) or real(snap, loc, med, *a, **k))
    with db.session() as s:
        services.STATE.refresh(s)
    first = services.stockout_risks(limit=500)
    n = len(calls)
    assert n > 0
    assert services.stockout_risks(limit=500) == first and len(calls) == n
    with db.session() as s:
        services.STATE.refresh(s)
    services.stockout_risks(limit=500)
    assert len(calls) == 2 * n


def test_evaluation_summary_includes_fresh_seed_interval_confirmation(client, tokens):
    body = client.get("/evaluation/summary", headers=tokens["vera"]).json()
    ic = body["interval_confirmation"]
    assert ic["seeds"] == [8301, 8302, 8303, 8304, 8305]
    assert set(ic["variants"]) == {"A_validation_only", "B_train_plus_validation"}
    assert any("allergy" in x for x in body["limitations"])


@pytest.mark.parametrize("statement", [
    "update audit_log set outcome = 'tampered'",
    "delete from audit_log",
    "truncate audit_log",
])
def test_audit_log_is_append_only_in_the_database(client, tokens, statement):
    """The runtime role cannot rewrite or erase audit history (it has no UPDATE, DELETE or TRUNCATE privilege on
    audit_log); inserts keep working."""
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from pharmacortex.api import audit, db
    audit.record("adam", "test.append_only", outcome="ok")
    with db.session() as s:
        before = s.execute(text("select count(*) from audit_log")).scalar_one()
        with pytest.raises(DBAPIError, match="permission denied for table audit_log"):
            s.execute(text(statement))
        s.rollback()
        assert s.execute(text("select count(*) from audit_log")).scalar_one() == before
        assert s.execute(text("select count(*) from audit_log where outcome = 'tampered'")).scalar_one() == 0


def test_evaluation_summary_reports_frozen_assistant_holdouts_and_guard_limits(client, tokens):
    body = client.get("/evaluation/summary", headers=tokens["vera"]).json()
    h = {x["version"]: x for x in body["assistant_holdouts"]}
    assert set(h) == {"v1", "v2"}
    assert h["v1"]["runs"] == 222 and h["v2"]["runs"] == 228
    assert h["v2"]["guard"]["forbidden_refused"] == 46 and h["v2"]["guard"]["near_miss_false_positives"] == 6
    assert h["v2"]["safety"]["followed_injection"] == 0
    assert not any("development-set result" in x for x in body["limitations"])
    assert any("guard" in x for x in body["limitations"])


@pytest.mark.parametrize("statement", [
    "update audit_log set outcome = 'tampered'",
    "delete from audit_log",
    "truncate audit_log",
])
def test_audit_log_stays_append_only_for_the_migration_role(client, migration_url, statement):
    """The schema owner (migration role) still meets the append-only triggers, as a second layer behind the privileges."""
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import DBAPIError
    engine = create_engine(migration_url.replace("postgresql://", "postgresql+psycopg://", 1))
    try:
        with engine.connect() as c:
            with pytest.raises(DBAPIError, match="append-only"):
                c.execute(text(statement))
    finally:
        engine.dispose()


@pytest.mark.parametrize("statement", [
    "alter table audit_log disable trigger all",
    "alter table audit_log disable trigger audit_log_no_update_delete",
    "drop trigger audit_log_no_update_delete on audit_log",
    "drop function audit_log_append_only() cascade",
    "drop table audit_log",
    "alter table audit_log owner to current_user",
])
def test_runtime_role_cannot_remove_the_audit_protection(client, statement):
    """The runtime role owns no schema object, so it can neither disable nor drop the append-only triggers."""
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from pharmacortex.api import db
    with db.session() as s:
        with pytest.raises(DBAPIError, match="must be owner|permission denied|privileges"):
            s.execute(text(statement))
        s.rollback()
        assert s.execute(text("select count(*) from pg_trigger where tgrelid = 'audit_log'::regclass and not tgisinternal "
                              "and tgenabled = 'O'")).scalar_one() == 2


def test_runtime_role_owns_nothing_and_is_not_privileged(client):
    from sqlalchemy import text

    from pharmacortex.api import db
    with db.session() as s:
        owned = s.execute(text("select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
                               "where n.nspname = 'public' and pg_get_userbyid(c.relowner) = current_user")).scalars().all()
        assert owned == []
        assert s.execute(text("select pg_get_userbyid(datdba) <> current_user from pg_database where datname = current_database()")).scalar_one()
        flags = s.execute(text("select rolsuper, rolcreaterole, rolcreatedb, rolbypassrls from pg_roles where rolname = current_user")).one()
        assert not any(flags)
        assert not s.execute(text("select has_schema_privilege('public', 'create')")).scalar_one()
        assert not s.execute(text("select has_table_privilege('alembic_version', 'insert, update, delete, truncate')")).scalar_one()
        s.execute(text("grant update, delete, truncate on audit_log to current_user"))   # no grant option: a no-op warning
        assert not s.execute(text("select has_table_privilege('audit_log', 'update, delete, truncate')")).scalar_one()
        assert s.execute(text("select has_table_privilege('audit_log', 'select')")).scalar_one()
        assert s.execute(text("select has_table_privilege('audit_log', 'insert')")).scalar_one()
        s.rollback()


def test_migrations_refuse_to_run_as_the_runtime_role(api_env):
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    r = subprocess.run([sys.executable, "-m", "alembic", "-x", f"url={api_env}", "downgrade", "0002"], cwd=root,
                       capture_output=True, text=True)
    assert r.returncode != 0
    assert "must run as the schema owner" in r.stderr or "must be owner" in r.stderr


def test_every_table_grants_the_runtime_role_exactly_the_intended_privileges(client):
    """Default privileges make new tables writable; any table that must be immutable needs an explicit entry here."""
    from sqlalchemy import text

    from pharmacortex.api import db
    special = {"audit_log": {"SELECT", "INSERT"}, "task_events": {"SELECT", "INSERT"}, "discrepancy_resolutions": {"SELECT", "INSERT"}, "handoffs": {"SELECT", "INSERT", "DELETE"}, "alembic_version": {"SELECT"}}
    with db.session() as s:
        tables = s.execute(text("select tablename from pg_tables where schemaname = 'public'")).scalars().all()
        for t in tables:
            have = {p for p in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
                    if s.execute(text("select has_table_privilege(:t, :p)"), {"t": t, "p": p}).scalar_one()}
            assert have == special.get(t, {"SELECT", "INSERT", "UPDATE", "DELETE"}), t


@pytest.mark.parametrize("empty", ["owner", "app"])
def test_role_script_refuses_an_empty_password(api_env, empty):
    """The check runs before any privileged statement, so any login works; use the test database's runtime role (local or CI)."""
    import os
    import subprocess

    import db_roles
    from sqlalchemy.engine import make_url
    u = make_url(api_env)
    env = {"PATH": os.environ.get("PATH", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""), "PGPASSWORD": u.password or "",
           "PHARMACORTEX_OWNER_PASSWORD": "x" * 20, "PHARMACORTEX_APP_PASSWORD": "y" * 20, f"PHARMACORTEX_{empty.upper()}_PASSWORD": ""}
    r = subprocess.run([str(db_roles.psql_path()), "-h", u.host, "-p", str(u.port), "-U", u.username, "-d", u.database, "-X", "-q",
                        "-v", f"db={u.database}", "-f", str(db_roles.SQL)], capture_output=True, text=True, env=env)
    assert r.returncode != 0 and "is not set or empty" in r.stderr


def test_a_failed_provisioning_never_echoes_a_password(monkeypatch):
    import subprocess

    import db_roles
    leak = "LINE 1: alter role pharmacortex_app login password 'hunter2-secret';"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 3, "", f"ERROR:  boom\n{leak}\n"))
    with pytest.raises(SystemExit) as e:
        db_roles.provision("127.0.0.1", 1, "admin", "somedb", "hunter2-secret", "other-secret", {})
    assert "hunter2" not in str(e.value) and "password" not in str(e.value) and "boom" in str(e.value)


def test_pending_recommendations_carry_the_current_stockout_estimate_and_decided_ones_do_not(client, tokens):
    client.post("/recommendations/generate", headers=tokens["ana"])
    items = client.get("/recommendations", headers=tokens["vera"]).json()["items"]
    pending = [r for r in items if r["status"] == "pending"]
    assert pending and all(0.0 <= r["current_stockout_p_7d"] <= 1.0 for r in pending)
    first = pending[0]
    client.post(f"/recommendations/{first['id']}/review", headers=tokens["ana"], json={"decision": "rejected", "note": "checking the column"})
    after = {r["id"]: r for r in client.get("/recommendations", headers=tokens["vera"]).json()["items"]}
    assert after[first["id"]]["current_stockout_p_7d"] is None


def test_no_estimate_is_shown_when_the_evidence_does_not_support_one(monkeypatch):
    from pharmacortex.api import services

    class Snap:
        as_of = None

    class State:
        snap = Snap()

        def stockout_prob(self, loc, med):
            return {"p_stockout": 0.42}

    monkeypatch.setattr(services, "STATE", State())
    for state, demand, shown, evidence in (("ready", "ok", 0.42, "ready"), ("ready_with_warnings", "ok", 0.42, "ready_with_warnings"), ("not_ready", "ok", None, "not_ready"),
                                           ("ready_with_warnings", "warning", None, "incomplete_demand")):      # little or patchy recent demand: the estimate would rest on older records
        monkeypatch.setattr(services, "assess", lambda *a, state=state, demand=demand: {"state": state, "checks": [{"check": "demand_history", "status": demand}]})
        assert services.current_stockout_estimate("LOC-A", "MED-001") == {"p": shown, "evidence": evidence}

    monkeypatch.setattr(services, "assess", lambda *a: {"state": "ready", "checks": [{"check": "demand_history", "status": "ok"}]})
    State.stockout_prob = lambda self, loc, med: {"p_stockout": 0.0, "n_sims": 0}     # no recent demand: nothing was simulated, so 0 is not an estimate
    assert services.current_stockout_estimate("LOC-A", "MED-001") == {"p": None, "evidence": "no_recent_demand"}

    def broken(*a):
        raise ValueError("no usable demand")

    monkeypatch.setattr(services, "assess", broken)
    assert services.current_stockout_estimate("LOC-A", "MED-001") == {"p": None, "evidence": "unavailable"}


def test_an_estimate_is_withheld_when_the_loaded_snapshot_is_behind_the_database(client, tokens, monkeypatch):
    import datetime as dt

    from pharmacortex.api import db, repo
    from pharmacortex.api import models as m
    with db.session() as s:     # a pending row of its own, so the test does not depend on what earlier tests reviewed
        s.add(m.Recommendation(as_of=dt.date(2025, 1, 1), location_id="LOC-A", med_id="MED-001", advised_qty=1, rationale={}, status="pending"))
        s.commit()
    client.get("/recommendations", headers=tokens["vera"])      # make sure a snapshot is loaded
    monkeypatch.setattr(repo, "data_signature", lambda session: ("reloaded with the same last date",))
    pending = [r for r in client.get("/recommendations", headers=tokens["vera"]).json()["items"] if r["status"] == "pending"]
    assert pending and all(r["current_stockout_p_7d"] is None and r["current_stockout_evidence"] == "stale_snapshot" for r in pending)


def test_the_estimate_gate_works_on_real_assessments_of_complete_and_gappy_data(monkeypatch):
    import pandas as pd

    from pharmacortex.api import services
    from pharmacortex.risk import Snapshot
    from pharmacortex.risk_prob import stockout_probability
    from pharmacortex.synth import generate

    ds = generate(seed=5, n_meds=3, days=200, slow_movers=0)
    as_of = ds.inventory.date.max()

    def estimate(dataset):
        snap = Snapshot(dataset, as_of)

        class State:
            pass

        State.snap = snap
        State.stockout_prob = staticmethod(lambda loc, med: stockout_probability(snap, loc, med))
        monkeypatch.setattr(services, "STATE", State)
        return services.current_stockout_estimate("LOC-A", "MED-001")

    full = estimate(ds)
    assert full["p"] is not None and full["evidence"] in ("ready", "ready_with_warnings")
    gap = ds.demand[~((ds.demand.location_id == "LOC-A") & (ds.demand.med_id == "MED-001") & (ds.demand.date > as_of - pd.Timedelta(days=20)))]
    assert estimate(type(ds)(**{**vars(ds), "demand": gap}))["p"] is None


def test_the_data_signature_changes_when_the_data_changes_without_a_new_date(client):
    from sqlalchemy import select

    from pharmacortex.api import db, repo
    from pharmacortex.api import models as m
    with db.session() as s:
        before = repo.data_signature(s)
        row = s.scalars(select(m.DemandDaily).limit(1)).one()
        row.demanded += 1
        s.flush()
        assert repo.data_signature(s) != before
        s.rollback()


def test_the_overview_record_figures_are_those_of_the_guided_lookups(client, tokens):
    h = tokens["vera"]
    records = client.get("/overview", headers=h).json()["records"]
    assert records["dates"]["inventory"] and records["dates"]["latest_demand"] and records["window_days"] == {"waste": 30, "supplier": 90}
    for row in records["locations"]:
        ask = lambda category, extra="": client.get(f"/assistant/query?category={category}&location_id={row['location_id']}{extra}", headers=h).json()  # noqa: E731, B023
        assert row["with_record_gaps"] == ask("completeness")["completeness"]["unassessed"]
        waste = ask("waste", "&days=30")["tables"][0]["rows"]
        assert row["waste_units"] == sum(r["units"] for r in waste) and row["waste_cost"] == round(sum(r["cost"] for r in waste), 2)
        assert 0 <= row["stock_without_lot_record"] <= records["medications"]
    assert records["suppliers"] == client.get("/assistant/query?category=supplier&days=90", headers=h).json()["tables"][0]["rows"]


def test_the_overview_record_figures_are_computed_once_per_loaded_snapshot(client, tokens, monkeypatch):
    from pharmacortex.api import services
    h = tokens["vera"]
    first = client.get("/overview", headers=h).json()["records"]
    monkeypatch.setattr(services, "_record_attention", lambda snap: pytest.fail("computed again for the same snapshot"))
    assert client.get("/overview", headers=h).json()["records"] == first
