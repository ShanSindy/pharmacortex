"""The database pool under load: no connection is held while the application computes, cold work is not repeated, errors do not stall the server and
connections come back after failures and abandoned requests. The pool keeps its production settings except where a test makes it smaller."""
import asyncio
import socket
import threading
import time

import pytest
from sqlalchemy import create_engine
from sqlalchemy import exc as sa_exc
from sqlalchemy.orm import sessionmaker


def held():
    from pharmacortex.api import db
    return db.engine().pool.checkedout()


def forget_analytics():
    """As in a process that has just started: no loaded data and nothing computed."""
    from pharmacortex.api import services
    services.STATE.ds = services.STATE._snap = None
    services._gaps = (None, {})


def together(n, call):
    barrier, results = threading.Barrier(n), []

    def run():
        barrier.wait()
        results.append(call())

    threads = [threading.Thread(target=run) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert len(results) == n
    return results


@pytest.fixture()
def one_connection(client, tokens, monkeypatch):
    """The application with a pool of one connection and a short wait, so that holding it through slow work shows at once."""
    from pharmacortex.api import db, settings
    small = create_engine(settings.database_url(), pool_size=1, max_overflow=0, pool_timeout=3)
    factory = sessionmaker(small, expire_on_commit=False)
    monkeypatch.setattr(db, "engine", lambda: small)
    monkeypatch.setattr(db, "_factory", lambda: factory)
    yield small
    small.dispose()


def watching(monkeypatch, module, name):
    """Record how many connections are out each time `module.name` runs."""
    seen, real = [], getattr(module, name)

    def wrapped(*a, **k):
        seen.append(held())
        return real(*a, **k)

    monkeypatch.setattr(module, name, wrapped)
    return seen


@pytest.mark.parametrize("path, params, function", [
    ("/overview", {}, "stockout_risks"),
    ("/risks/stockout", {}, "stockout_risks"),
    ("/risks/expiry", {}, "expiry_risks"),
    ("/anomalies", {}, "anomalies"),
    ("/overview", {}, "record_attention"),
    ("/monitoring/forecast", {}, "monitoring.forecast_report"),
    ("/assistant/query", {"category": "stockout", "location_id": "LOC-A"}, "insights.query"),
])
def test_no_connection_is_held_while_an_endpoint_computes(client, tokens, monkeypatch, path, params, function):
    from pharmacortex import insights, monitoring
    from pharmacortex.api import services
    module = {"insights": insights, "monitoring": monitoring}.get(function.rpartition(".")[0], services)
    seen = watching(monkeypatch, module, function.split(".")[-1])
    assert client.get(path, headers=tokens["vera"], params=params).status_code == 200
    assert seen and set(seen) == {0}, seen


def test_no_connection_is_held_while_current_estimates_are_computed(client, tokens, monkeypatch):
    from pharmacortex.api import services
    forget_analytics()                      # earlier tests change the data; estimates are computed only from data loaded after the last change
    assert client.post("/recommendations/generate", headers=tokens["ana"]).status_code == 200
    seen = watching(monkeypatch, services, "current_stockout_estimate")
    assert client.get("/recommendations", headers=tokens["vera"]).status_code == 200
    assert seen and set(seen) == {0}, seen


def test_more_simultaneous_pages_than_connections_are_all_served(client, tokens, one_connection, monkeypatch):
    from pharmacortex.api import services
    real = services.stockout_risks

    def slow(*a, **k):
        time.sleep(1)                                   # stands for the seconds of a cold computation
        return real(*a, **k)

    monkeypatch.setattr(services, "stockout_risks", slow)
    replies = together(6, lambda: client.get("/overview", headers=tokens["vera"]).status_code)
    assert replies == [200] * 6
    assert one_connection.pool.checkedout() == 0


def test_concurrent_first_requests_load_the_data_once(client, tokens, monkeypatch):
    from pharmacortex.api import repo
    loads, real = [], repo.load_dataset

    def counted(session):
        loads.append(1)
        return real(session)

    monkeypatch.setattr(repo, "load_dataset", counted)
    forget_analytics()
    assert together(8, lambda: client.get("/overview", headers=tokens["vera"]).status_code) == [200] * 8
    assert len(loads) == 1


def test_concurrent_first_requests_compute_each_series_once(client, tokens, monkeypatch):
    from pharmacortex import claims
    from pharmacortex.api import services
    calls, real = [], claims.stockout_gap

    def counted(*a, **k):
        calls.append(a[1:3])
        time.sleep(0.01)                                # long enough for the other requests to arrive during the computation
        return real(*a, **k)

    assert client.get("/overview", headers=tokens["vera"]).status_code == 200      # data loaded
    monkeypatch.setattr(claims, "stockout_gap", counted)
    services._gaps = (None, {})
    assert together(5, lambda: client.get("/risks/stockout", headers=tokens["vera"]).status_code) == [200] * 5
    assert len(calls) == len(set(calls)) == services.series_count()


def test_a_pool_timeout_answers_busy_and_writes_nothing(client, tokens, monkeypatch):
    from pharmacortex.api import audit, services

    def exhausted(*a, **k):
        raise sa_exc.TimeoutError("QueuePool limit reached")

    written = []
    monkeypatch.setattr(services, "overview", exhausted)
    monkeypatch.setattr(audit, "record", lambda *a, **k: written.append(a))
    r = client.get("/overview", headers=tokens["vera"])
    assert r.status_code == 503 and r.headers["retry-after"] and "QueuePool" not in r.text
    assert written == []                                # a record would need a connection from the pool that has none


def test_an_unexpected_error_is_recorded_off_the_event_loop_and_survives_a_failing_record(client, tokens, monkeypatch):
    from pharmacortex.api import audit, services

    def broken(*a, **k):
        raise RuntimeError("boom")

    on_loop = []

    def record(*a, **k):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)                        # a blocking write here would stall every request
        except RuntimeError:
            on_loop.append(False)
        raise sa_exc.TimeoutError("no connection for the record either")

    monkeypatch.setattr(services, "overview", broken)
    monkeypatch.setattr(audit, "record", record)
    for _ in range(12):                                 # more failures than the pool has connections
        r = client.get("/overview", headers=tokens["vera"])
        assert r.status_code == 500 and r.json()["error"]["request_id"] and "boom" not in r.text
    assert on_loop == [False] * 12
    assert held() == 0


def test_a_request_the_caller_abandons_returns_its_connection(client, tokens, one_connection, monkeypatch):
    import httpx
    import uvicorn

    from pharmacortex.api import services
    from pharmacortex.api.main import create_app
    release, started, real = threading.Event(), threading.Event(), services.stockout_risks

    def blocked(*a, **k):
        started.set()
        release.wait(30)
        return real(*a, **k)

    monkeypatch.setattr(services, "stockout_risks", blocked)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="critical"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 30
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        base = f"http://127.0.0.1:{port}"
        with pytest.raises(httpx.ReadTimeout):
            httpx.get(f"{base}/overview", headers=tokens["vera"], timeout=1)
        assert started.wait(10)
        assert httpx.get(f"{base}/locations", headers=tokens["vera"], timeout=10).status_code == 200      # the only connection is free although the first request still runs
        release.set()
        deadline = time.monotonic() + 30
        while one_connection.pool.checkedout() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert one_connection.pool.checkedout() == 0
    finally:
        release.set()
        server.should_exit = True
        thread.join(timeout=30)


def test_simultaneous_sign_ins_are_answered_and_leave_no_connection_behind(client, tokens, one_connection):
    def sign_in():
        r = client.post("/auth/login", json={"username": "vera", "password": "vera-test-password-123"})
        assert r.status_code == 200 or "authentication is busy" in r.text, r.text      # the bounded password verifier, never a pool timeout
        return r.status_code

    replies = together(12, sign_in)
    assert 200 in replies, replies
    assert one_connection.pool.checkedout() == 0


@pytest.mark.parametrize("path, params", [
    ("/auth/me", {}), ("/locations", {}), ("/medications", {}), ("/suppliers", {}), ("/inventory/balances", {}), ("/recommendations", {}), ("/models", {}), ("/audit", {}),
    ("/tasks/access", {}), ("/tasks", {}), ("/tasks/summary", {}), ("/handoffs", {}), ("/health", {}),
])
def test_no_connection_is_held_when_the_result_leaves_the_endpoint(client, tokens, monkeypatch, path, params):
    """The result of a plain endpoint is validated on another worker thread. A request that still holds its connection then waits for a thread, while the threads may
    all be waiting for connections: nothing moves until the pool times out."""
    import fastapi.routing
    seen, real = [], fastapi.routing.serialize_response

    async def watched(*a, **k):
        seen.append(held())
        return await real(*a, **k)

    monkeypatch.setattr(fastapi.routing, "serialize_response", watched)
    assert client.get(path, headers=tokens["adam"], params=params).status_code == 200
    assert seen == [0], seen


def test_a_long_held_connection_is_logged_without_anything_from_the_request(client, monkeypatch, caplog):
    from sqlalchemy import select

    from pharmacortex.api import db
    monkeypatch.setattr(db, "SLOW_HOLD_SECONDS", 1.0)
    with caplog.at_level("WARNING", logger="pharmacortex.db"):
        with db.session() as s:
            s.execute(select(1))
        assert not caplog.records
        with db.session() as s:
            s.execute(select(1))
            time.sleep(1.2)
    assert len(caplog.records) == 1 and "held for" in caplog.records[0].getMessage() and "SELECT" not in caplog.text


@pytest.mark.parametrize("question, reads", [
    ("demand forecast for MED-001 at LOC-A", "forecast"), ("Was the data ready when the recommendation for MED-002 at LOC-B was made?", "readiness_evidence")])
def test_a_typed_question_never_needs_a_second_connection(client, tokens, one_connection, monkeypatch, question, reads):
    """What the question reads is released before anything else, the audit record included, asks the pool for a connection."""
    from pharmacortex.api import services
    seen = watching(monkeypatch, services, reads)
    r = client.post("/assistant/ask", headers=tokens["vera"], json={"question": question})
    assert r.status_code == 200, r.text
    assert seen and one_connection.pool.checkedout() == 0


def test_a_failed_readiness_read_releases_its_connection(client, monkeypatch):
    from sqlalchemy import select

    from pharmacortex.api import db, services

    def broken(*a, **k):
        raise ValueError("unreadable")

    monkeypatch.setattr(services, "read_snapshot", broken)
    with db.session() as s:
        s.execute(select(1))
        with pytest.raises(ValueError):
            services.readiness_evidence(s)
        assert held() == 0


@pytest.mark.parametrize("path, params", [("/forecast/LOC-A/MED-001", {}), ("/assistant/query", {"category": "forecast", "location_id": "LOC-A"})])
def test_no_connection_is_held_while_a_forecast_is_computed(client, tokens, monkeypatch, path, params):
    from pharmacortex.api import services
    seen = watching(monkeypatch, services, "forecast_with")
    assert client.get(path, headers=tokens["vera"], params=params).status_code == 200
    assert seen and set(seen) == {0}, seen


def test_the_remaining_cold_computations_run_one_at_a_time(client, tokens, monkeypatch):
    from pharmacortex.api import services
    assert client.get("/overview", headers=tokens["vera"]).status_code == 200
    owned = []

    def watch(target, name):
        real = getattr(target, name)

        def wrapped(*a, **k):
            owned.append((name, services._compute_lock._is_owned()))
            return real(*a, **k)

        monkeypatch.setattr(target, name, wrapped)

    watch(services, "record_attention")
    watch(type(services.STATE.snap), "expiry_risk")
    assert client.get("/overview", headers=tokens["vera"]).status_code == 200
    assert {n for n, _ in owned} == {"record_attention", "expiry_risk"} and all(held_lock for _, held_lock in owned), owned[:5]


def test_a_pool_timeout_inside_a_typed_question_is_reported_as_busy(client, tokens, monkeypatch):
    from pharmacortex.api import services

    def exhausted(*a, **k):
        raise sa_exc.TimeoutError("QueuePool limit reached")

    monkeypatch.setattr(services, "forecast", exhausted)
    r = client.post("/assistant/ask", headers=tokens["vera"], json={"question": "demand forecast for MED-001 at LOC-A"})
    assert r.status_code == 503, r.text


@pytest.mark.parametrize("module, name, path", [("claims", "stockout_gap", "/risks/stockout"), ("repo", "load_dataset", "/overview")])
def test_work_that_fails_leaves_no_request_waiting_and_is_done_again(client, tokens, monkeypatch, module, name, path):
    """Requests queued behind a computation or a load that raises each get an answer, nothing half-done is kept and the next request succeeds."""
    import importlib

    from pharmacortex.api import services
    owner = importlib.import_module(f"pharmacortex.api.{module}" if module == "repo" else f"pharmacortex.{module}")
    assert client.get("/overview", headers=tokens["vera"]).status_code == 200
    if module == "repo":
        forget_analytics()
    else:
        services._gaps = (None, {})

    def broken(*a, **k):
        time.sleep(0.05)                                # long enough for the others to queue
        raise RuntimeError("boom")

    with monkeypatch.context() as failing:
        failing.setattr(owner, name, broken)
        assert together(5, lambda: client.get(path, headers=tokens["vera"]).status_code) == [500] * 5
    assert client.get(path, headers=tokens["vera"]).status_code == 200
    assert held() == 0
