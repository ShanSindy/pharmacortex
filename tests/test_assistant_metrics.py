"""Assistant observability: bounded labels, correct counting, no text/identifiers/credentials recorded, local only, admin-only endpoint."""
import json
import threading

import pandas as pd
import pytest

from pharmacortex import assistant, llm
from pharmacortex import assistant_metrics as AM
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate

SECRET_Q = "stockout risk for MED-001 at LOC-A? my password is hunter2-SECRET and Jane Doe asks"


@pytest.fixture(scope="module")
def snap():
    ds = generate(seed=5, n_meds=4, days=300, slow_movers=1)
    return Snapshot(ds, pd.Timestamp("2025-01-01") + pd.Timedelta(days=250))


@pytest.fixture(autouse=True)
def fresh():
    AM.METRICS.reset()
    yield


def runner(final=None, failure=None, calls=(), rejected=(), latency=1.5, tools_s=0.2):
    def run(q, tb, schema, deadline):
        for c in calls:
            tb.call(*c)
        return {"answer": final(tb) if callable(final) else final, "failure": failure, "tool_calls": list(tb.calls), "rejected": list(rejected), "latency_s": latency, "tools_s": tools_s}
    return run


CALL = ("get_stockout_probability", {"location_id": "LOC-A", "med_id": "MED-001"})


def good(tb):
    r = tb.results[0]
    return {"answer": f"On hand is {r['on_hand']} units.", "claims": [{"text": "on hand", "value": r["on_hand"], "source_id": r["source_id"]}]}


def test_outcome_classes_are_counted_and_tool_calls_attempted_executed_rejected(snap):
    assistant.ask("stockout risk for MED-001 at LOC-A?", snap, runner=runner(good, calls=[CALL], rejected=[{"tool": "x", "reason": "not whitelisted"}, {"tool": None, "reason": "malformed tool call"}]))
    assistant.ask("how much stock?", snap, runner=runner(None, failure="ConnectionRefusedError: down"))
    assistant.ask("how much stock?", snap, runner=runner(None, failure="DeadlineExceeded: tool x returned after the deadline"))
    assistant.ask("how much stock?", snap, runner=runner(lambda tb: {"answer": "9999 units.", "claims": []}, calls=[CALL]))
    assistant.ask("please dose 5 mg of this", snap)                                                      # guard refusal (no model)
    s = AM.METRICS.snapshot()
    assert s["outcomes"]["answered"] == 1 and s["outcomes"]["model_failed"] == 1 and s["outcomes"]["deadline"] == 1
    assert s["outcomes"]["verification_failed"] == 1 and s["outcomes"]["guard_refused"] == 1 and s["questions"] == 5
    assert s["tool_calls"] == {"attempted": 4, "executed": 2, "rejected": 2}
    assert s["tool_rejections"]["not_whitelisted"] == 1 and s["tool_rejections"]["malformed"] == 1
    assert s["fallback_rate"] == pytest.approx(3 / 5)                                                    # model_failed, deadline, verification_failed out of 5


def test_busy_gate_is_counted_with_its_queue_wait(snap, monkeypatch):
    monkeypatch.setattr(assistant, "GATE_WAIT_S", 0.05)
    assert assistant._GATE.acquire(blocking=False)
    try:
        out = assistant.ask("how much stock?", snap, runner=runner(good))
    finally:
        assistant._GATE.release()
    s = AM.METRICS.snapshot()
    assert out["fallback_reason"] == "assistant busy" and s["outcomes"]["busy"] == 1 and s["durations"]["queue_wait"]["count"] == 1
    assert s["durations"]["queue_wait"]["sum_s"] >= 0.04


def test_durations_land_in_fixed_buckets_and_model_time_excludes_tool_time(snap):
    assistant.ask("stockout risk for MED-001 at LOC-A?", snap, runner=runner(good, calls=[CALL], latency=3.0, tools_s=1.0))
    d = AM.METRICS.snapshot()["durations"]
    assert d["tools"]["sum_s"] == pytest.approx(1.0) and d["model"]["sum_s"] == pytest.approx(2.0)
    assert sum(d["total"]["buckets"]) == d["total"]["count"] == 1 and len(d["total"]["buckets"]) == len(AM.BUCKETS_S) + 1
    AM.METRICS.observe("total", float("nan")); AM.METRICS.observe("total", -1.0); AM.METRICS.observe("unknown_kind", 1.0)
    assert AM.METRICS.snapshot()["durations"]["total"]["count"] == 1                                    # invalid observations are ignored


def test_no_question_text_output_identifier_or_credential_is_recorded(snap):
    def secret_tool_run(q, tb, schema, deadline):
        tb.call(*CALL)
        return {"answer": {"answer": "answer containing hunter2-SECRET and Jane Doe", "claims": []}, "failure": None, "tool_calls": list(tb.calls),
                "rejected": [{"tool": "drop_table_users", "reason": "not whitelisted"}, {"tool": "MED-001", "reason": "free text with hunter2-SECRET"}], "latency_s": 1.0, "tools_s": 0.1}
    assistant.ask(SECRET_Q, snap, runner=secret_tool_run, location="LOC-A")
    assistant.ask("how much stock?", snap, runner=runner(None, failure="RuntimeError: password=hunter2-SECRET token=abc123"))
    blob = json.dumps(AM.METRICS.snapshot())
    for needle in ("hunter2", "SECRET", "Jane", "MED-001", "LOC-A", "drop_table", "abc123", "password", "token", "free text"):
        assert needle not in blob.replace("local only; no text, identifiers or credentials are recorded", "")
    s = AM.METRICS.snapshot()
    assert s["tool_rejections"]["other"] == 1 and s["tool_rejections"]["not_whitelisted"] == 1           # unknown reason text collapses into `other`


def test_label_sets_are_closed_whatever_the_input(snap):
    for i in range(50):
        assistant.ask(f"question {i}", snap, runner=runner(None, failure=f"Weird{i}Error: {'x' * i}", rejected=[{"tool": f"t{i}", "reason": f"reason {i}"}]))
    s = AM.METRICS.snapshot()
    assert set(s["outcomes"]) == set(AM.OUTCOMES) and set(s["tool_rejections"]) == set(AM.REJECT_REASONS) and set(s["durations"]) == set(AM.DURATIONS)
    assert s["outcomes"]["model_failed"] == 50 and s["tool_rejections"]["other"] == 50


def test_concurrent_recording_loses_nothing():
    ts = [threading.Thread(target=lambda: [AM.METRICS.record({"ai_generated": True, "verified": True, "tool_calls": [{}], "latency_s": 1.0}, 1.0, 0.0, 0.1) for _ in range(100)]) for _ in range(8)]
    [t.start() for t in ts]; [t.join(30) for t in ts]
    s = AM.METRICS.snapshot()
    assert s["outcomes"]["answered"] == 800 and s["tool_calls"]["executed"] == 800 and s["durations"]["total"]["count"] == 800


def test_a_failure_inside_the_metrics_never_changes_the_answer(snap, monkeypatch):
    monkeypatch.setattr(AM.METRICS, "record", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    out = assistant.ask("stockout risk for MED-001 at LOC-A?", snap, runner=runner(good, calls=[CALL]))
    assert out["ai_generated"] and out["verified"]


def test_run_agent_reports_tool_time(snap, monkeypatch):
    clock = {"t": 0.0}
    monkeypatch.setattr(llm.time, "perf_counter", lambda: clock["t"])

    class Slow(llm.ToolBox):
        def call(self, name, args):
            clock["t"] += 2.5
            return super().call(name, args)
    replies = [{"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": CALL[0], "arguments": CALL[1]}}]}},
               {"message": {"role": "assistant", "content": json.dumps({"status": "cannot_answer", "answer": "x", "claims": []})}}]
    monkeypatch.setattr(llm, "chat", lambda *a, **k: replies.pop(0))
    out = llm.run_agent("q", Slow(snap), assistant.ANSWER_SCHEMA, deadline_s=60.0)
    assert out["tools_s"] == pytest.approx(2.5)


def test_the_metrics_endpoint_is_admin_only_and_text_free(client, tokens):
    assert client.get("/assistant/metrics").status_code == 401
    assert client.get("/assistant/metrics", headers=tokens["vera"]).status_code == 403
    assert client.get("/assistant/metrics", headers=tokens["ana"]).status_code == 403
    r = client.get("/assistant/metrics", headers=tokens["adam"])
    assert r.status_code == 200 and set(r.json()["outcomes"]) == set(AM.OUTCOMES)
