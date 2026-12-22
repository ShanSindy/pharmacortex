"""Measured latency of representative workloads on a synthetic dataset in a disposable database of the project-local PostgreSQL (never the operational database).

    python experiments/performance_measure.py [--out docs/results/performance_measurements.json] [--reps 15]

Records the hardware, the dataset sizes, repetitions, latency percentiles (wall time through the real FastAPI app with a test client, so it includes authentication,
validation, SQL and serialisation but not network or browser time) and the number of SQL statements per request. No index or setting is changed; this script only
measures. Numbers are for this machine at this time, with other applications possibly running, and are not a capacity claim."""
import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import time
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


def hardware() -> dict:
    out = {"platform": platform.platform(), "python": platform.python_version(), "logical_cpus": os.cpu_count()}
    try:
        ps = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name; [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)"],
                            capture_output=True, text=True, timeout=30).stdout.split("\n")
        out["cpu"], out["ram_gb"] = ps[0].strip(), ps[1].strip()
    except Exception:    # noqa: BLE001
        out["cpu"] = platform.processor()
    return out


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default="docs/results/performance_measurements.json"); ap.add_argument("--reps", type=int, default=15); a = ap.parse_args()
    dev_db.start()
    name = f"pharmacortex_test_perf{uuid.uuid4().hex[:8]}"
    require_scratch(name)
    dev_db.ensure_database(name)
    env = {**os.environ, "PHARMACORTEX_DATABASE_URL": dev_db.uri(name), "PHARMACORTEX_MIGRATION_DATABASE_URL": dev_db.uri(name, owner=True)}
    os.environ.update({k: env[k] for k in ("PHARMACORTEX_DATABASE_URL", "PHARMACORTEX_MIGRATION_DATABASE_URL")})
    quiet = 0x08000000 if sys.platform == "win32" else 0
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True, capture_output=True, creationflags=quiet)
    rows: list[dict] = []
    try:
        from fastapi.testclient import TestClient
        from sqlalchemy import event

        from pharmacortex.api import db, repo, security, services
        from pharmacortex.api import models as m
        from pharmacortex.api.main import create_app
        from pharmacortex.synth import generate
        ds = generate(seed=2026, n_meds=30, days=730, slow_movers=6)
        with db.session() as s:
            repo.import_dataset(s, ds)
            for n, r in (("vera", "viewer"), ("ana", "analyst"), ("adam", "admin")):
                s.add(m.User(username=n, password_hash=security.hash_password(f"{n}-perf-password-123"), role=r))
            s.commit()
        client = TestClient(create_app(), raise_server_exceptions=False)
        hdr = {n: {"Authorization": "Bearer " + client.post("/auth/login", json={"username": n, "password": f"{n}-perf-password-123"}).json()["access_token"]} for n in ("vera", "ana", "adam")}
        stmts: list[str] = []
        event.listen(db.engine(), "before_cursor_execute", lambda conn, cur, st, *r: stmts.append(st))

        def measure(label: str, fn, reps: int, note: str = "") -> None:
            fn()                                                        # warm-up (not counted)
            times, counts = [], []
            for _ in range(reps):
                stmts.clear(); t = time.perf_counter(); fn(); times.append((time.perf_counter() - t) * 1000); counts.append(len(stmts))
            rows.append({"workload": label, "reps": reps, "ms_p50": round(statistics.median(times), 1), "ms_p95": round(pct(times, 95), 1), "ms_max": round(max(times), 1),
                         "sql_statements_per_call": int(statistics.median(counts)), "note": note})
            print(f"{label:48s} p50 {rows[-1]['ms_p50']:8.1f} ms  p95 {rows[-1]['ms_p95']:8.1f} ms  sql/call {rows[-1]['sql_statements_per_call']}")

        gen = lambda: client.post("/recommendations/generate", headers=hdr["ana"])   # noqa: E731
        measure("recommendation generation (all locations, incl. readiness snapshots)", gen, max(3, a.reps // 4), "creates rows; each call stores a new batch")
        import cProfile
        import io
        import pstats
        with db.session() as s:                                          # where does generation spend its time? (a single profiled call; nothing is changed)
            pr = cProfile.Profile(); pr.enable(); services.make_recommendations(s); pr.disable(); s.rollback()
        st = pstats.Stats(pr, stream=io.StringIO()); total = st.total_tt
        top = sorted(((v[3], k) for k, v in st.stats.items() if k[2] in ("make_recommendations", "explain", "compute", "stockout_probability", "infer_reorder_policy", "snapshot", "assess")), reverse=True)
        profile = [{"function": f"{k[0].split(chr(92))[-1]}:{k[2]}", "cumulative_s": round(c, 2), "share_of_call": round(c / total, 2)} for c, k in top]
        for _ in range(3):
            gen()                                                       # a realistic backlog of stored recommendations
        n_rec = int(dev_db.run("psql", *dev_db._admin(name)[0], "-t", "-A", "-c", "select count(*) from recommendations", env=dev_db._admin(name)[1]).stdout.strip())
        measure("inventory dashboard (/overview)", lambda: client.get("/overview", headers=hdr["vera"]), a.reps)
        measure("review queue (pending list with stored readiness)", lambda: client.get("/recommendations?status=pending", headers=hdr["vera"]), a.reps)
        measure("recommendation list, all statuses", lambda: client.get("/recommendations", headers=hdr["vera"]), a.reps)
        items = client.get("/recommendations?status=pending", headers=hdr["vera"]).json()["items"]
        for i in items[:5]:
            client.post(f"/recommendations/{i['id']}/review", headers=hdr["ana"], json={"decision": "accepted", "note": "measure"})
        measure("review history (accepted list: reviewer, note, review time)", lambda: client.get("/recommendations?status=accepted", headers=hdr["vera"]), a.reps)
        measure("audit history (/audit)", lambda: client.get("/audit", headers=hdr["adam"]), a.reps)
        loc, med = ds.locations.location_id.iloc[0], ds.catalog.med_id.iloc[0]
        measure("forecast for one series (/forecast)", lambda: client.get(f"/forecast/{loc}/{med}", headers=hdr["vera"]), a.reps)
        measure("stockout risks, all series (/risks/stockout)", lambda: client.get("/risks/stockout", headers=hdr["vera"]), max(3, a.reps // 4), "Monte-Carlo per series, memoised per loaded snapshot after the first call")

        from pharmacortex.tools import ToolBox
        tb = ToolBox(services.STATE.snap)
        measure("assistant tool: get_stockout_probability (Monte-Carlo, computed per call here)", lambda: tb.call("get_stockout_probability", {"location_id": loc, "med_id": med}), a.reps)
        measure("assistant tool: get_replenishment_advice", lambda: tb.call("get_replenishment_advice", {"location_id": loc, "med_id": med}), a.reps)
        if hasattr(services, "readiness_evidence"):
            def readiness_tool():
                with db.session() as s:
                    ToolBox(services.STATE.snap, readiness=services.readiness_evidence(s)).call("get_recommendation_readiness", {"location_id": loc, "med_id": med})
            measure("assistant tool: get_recommendation_readiness (evidence read + call)", readiness_tool, a.reps)

        from pharmacortex import reco_readiness
        snap = services.STATE.snap
        measure("readiness snapshot for one recommendation", lambda: reco_readiness.snapshot(snap, loc, med), a.reps)

        sizes = {t: int(dev_db.run("psql", *dev_db._admin(name)[0], "-t", "-A", "-c", f"select count(*) from {t}", env=dev_db._admin(name)[1]).stdout.strip())
                 for t in ("demand_daily", "lots", "purchase_orders", "recommendations", "audit_log")}
        t = time.perf_counter(); dump = dev_db.backup(name); t_backup = time.perf_counter() - t
        target = f"pharmacortex_test_perfrestore{uuid.uuid4().hex[:6]}"
        t = time.perf_counter(); dev_db.restore(dump, target); t_restore = time.perf_counter() - t
        dev_db.drop_test_database(target); dump.unlink(missing_ok=True)
        rows.append({"workload": "backup (pg_dump custom format) / restore into a new database", "reps": 1, "ms_p50": round(t_backup * 1000, 0), "ms_p95": round(t_restore * 1000, 0),
                     "sql_statements_per_call": None, "note": f"ms_p50 = backup, ms_p95 column = restore (single run); dump {dump.name if False else ''}"})
        print(f"backup {t_backup:.1f}s  restore {t_restore:.1f}s")
        sizes["recommendations_at_measurement"] = n_rec
    finally:
        db.engine().dispose()
        dev_db.drop_test_database(name)
    res = {"role": "measurement only; no index or setting was changed", "hardware": hardware(), "dataset": {"medications": 36, "locations": 3, "days": 730, "rows": sizes}, "generation_profile": profile, "measurements": rows}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
