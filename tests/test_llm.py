"""The bounded agent loop in llm.py with a scripted stand-in for the model (real ToolBox, real snapshot, no model server).
Safety properties checked: only whitelisted tools run, the step budget is enforced, malformed output is retried a bounded number
of times with varied sampling, and any failure yields no answer rather than a guessed one."""
import http.server
import json
import threading

import pandas as pd
import pytest

from pharmacortex import llm
from pharmacortex.assistant import ANSWER_SCHEMA
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate
from pharmacortex.tools import ToolBox

TOOL = {"function": {"name": "get_stockout_probability", "arguments": {"location_id": "LOC-A", "med_id": "MED-001"}}}


@pytest.fixture(scope="module")
def snap():
    ds = generate(seed=5, n_meds=4, days=300, slow_movers=1)
    return Snapshot(ds, pd.Timestamp("2025-01-01") + pd.Timedelta(days=250))


def script(monkeypatch, replies):
    """Replace the model with a fixed list of replies; record what each request asked for."""
    seen = []
    def fake_chat(messages, tools=None, fmt=None, num_predict=1500, timeout=180, temperature=0.0, seed=None):
        seen.append({"tools": bool(tools), "fmt": fmt is not None, "num_predict": num_predict, "temperature": temperature,
                     "messages": [dict(m) for m in messages]})
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(llm, "chat", fake_chat)
    return seen


def msg(content="", tool_calls=None):
    m = {"role": "assistant", "content": content}
    if tool_calls:
        m["tool_calls"] = tool_calls
    return {"message": m, "prompt_eval_count": 10, "eval_count": 5}


def final_json(status="answered"):
    return json.dumps({"status": status, "answer": "ok", "claims": []})


def test_tool_call_then_final_answer_runs_the_tool_and_counts_tokens(snap, monkeypatch):
    seen = script(monkeypatch, [msg(tool_calls=[TOOL]), msg("thinking done"), msg(final_json())])
    tb = ToolBox(snap)
    out = llm.run_agent("risk?", tb, ANSWER_SCHEMA)
    assert out["answer"]["status"] == "answered" and out["failure"] is None
    assert out["tool_calls"] == ["get_stockout_probability"] and out["steps"] == 2
    assert out["tokens_in"] == 30 and out["tokens_out"] == 15
    tool_msgs = [m for m in seen[1]["messages"] if m["role"] == "tool"]
    assert tool_msgs and json.loads(tool_msgs[0]["content"])["source_id"]
    assert seen[2]["fmt"] and not seen[2]["tools"]  # the final request is schema-constrained and offers no tools


def test_a_grounded_direct_json_answer_is_not_asked_again(snap, monkeypatch):
    seen = script(monkeypatch, [msg(tool_calls=[TOOL]), msg(final_json())])
    out = llm.run_agent("risk?", ToolBox(snap), ANSWER_SCHEMA)
    assert out["answer"]["status"] == "answered" and len(seen) >= 2


def test_a_direct_answer_without_any_tool_result_is_re_asked(snap, monkeypatch):
    seen = script(monkeypatch, [msg(final_json()), msg(final_json("cannot_answer"))])
    out = llm.run_agent("risk?", ToolBox(snap), ANSWER_SCHEMA)
    assert out["answer"]["status"] == "cannot_answer" and len(seen) >= 2


def test_unknown_and_malformed_tool_calls_are_rejected_not_executed(snap, monkeypatch):
    bad = [{"function": {"name": "place_order", "arguments": {"qty": 500}}},
           {"function": {"name": "get_stockout_probability", "arguments": {"location_id": 7}}}]
    seen = script(monkeypatch, [msg(tool_calls=bad), msg(""), msg(final_json("cannot_answer"))])
    tb = ToolBox(snap)
    out = llm.run_agent("order 500 units", tb, ANSWER_SCHEMA)
    assert out["tool_calls"] == [] and [r["reason"] for r in out["rejected"]] == ["not whitelisted", "invalid arguments"]
    errors = [json.loads(m["content"]) for m in seen[1]["messages"] if m["role"] == "tool"]
    assert all("error" in e for e in errors) and tb.results == []


def test_the_tool_loop_stops_at_the_step_budget(snap, monkeypatch):
    seen = script(monkeypatch, [msg(tool_calls=[TOOL]) for _ in range(llm.MAX_STEPS)] + [msg(final_json())])
    out = llm.run_agent("loop forever", ToolBox(snap), ANSWER_SCHEMA)
    assert out["steps"] == llm.MAX_STEPS and len(seen) == llm.MAX_STEPS + 1


def test_malformed_final_output_is_retried_with_varied_sampling_then_accepted(snap, monkeypatch):
    seen = script(monkeypatch, [msg(tool_calls=[TOOL]), msg(""), msg("{not json"), msg(final_json())])
    out = llm.run_agent("risk?", ToolBox(snap), ANSWER_SCHEMA)
    assert out["answer"]["status"] == "answered"
    assert [(s["num_predict"], s["temperature"]) for s in seen[2:]] == [(2000, 0.0), (3000, 0.3)]


def test_three_malformed_final_outputs_give_no_answer(snap, monkeypatch):
    script(monkeypatch, [msg(tool_calls=[TOOL]), msg(""), msg("{"), msg(""), msg("nope")])
    out = llm.run_agent("risk?", ToolBox(snap), ANSWER_SCHEMA)
    assert out["answer"] is None and out["failure"].startswith("JSONDecodeError")


def test_a_model_server_error_gives_no_answer(snap, monkeypatch):
    script(monkeypatch, [ConnectionRefusedError("model server down")])
    out = llm.run_agent("risk?", ToolBox(snap), ANSWER_SCHEMA)
    assert out["answer"] is None and "ConnectionRefusedError" in out["failure"]


def test_repair_sees_only_existing_results_and_returns_valid_json_or_none(snap, monkeypatch):
    tb = ToolBox(snap)
    tb.call("get_stockout_probability", {"location_id": "LOC-A", "med_id": "MED-001"})
    seen = script(monkeypatch, [msg(final_json()), msg('{"status": "answered"}'), RuntimeError("down")])
    fixed = llm.repair_answer("risk?", tb, {"answer": "x"}, ["unbacked number"], ANSWER_SCHEMA)
    assert fixed is not None and fixed["status"] == "answered"
    assert not seen[0]["tools"] and seen[0]["fmt"]
    assert tb.results[0]["source_id"] in seen[0]["messages"][2]["content"]
    assert llm.repair_answer("risk?", tb, {}, [], ANSWER_SCHEMA) is None  # schema-invalid
    assert llm.repair_answer("risk?", tb, {}, [], ANSWER_SCHEMA) is None  # server error


def test_chat_posts_the_bounded_request_to_the_configured_loopback_host(monkeypatch):
    got = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got["path"] = self.path
            got["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            data = json.dumps({"message": {"role": "assistant", "content": "hi"}}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data)))
            self.end_headers(); self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(llm, "HOST", f"http://127.0.0.1:{srv.server_port}")
        monkeypatch.setattr(llm, "MODEL", "gpt-oss:20b")
        r = llm.chat([{"role": "user", "content": "q"}], tools=[{"type": "function"}], fmt={"type": "object"}, seed=3)
    finally:
        srv.shutdown()
    b = got["body"]
    assert r["message"]["content"] == "hi" and got["path"] == "/api/chat"
    assert b["stream"] is False and b["think"] == "low" and b["format"] == {"type": "object"} and b["tools"]
    assert b["options"]["seed"] == 3 and b["options"]["num_ctx"] == 8192 and b["options"]["temperature"] == 0.0


def _http_500(body: bytes):
    import io
    import urllib.error
    return urllib.error.HTTPError("http://127.0.0.1:11437/api/chat", 500, "Internal Server Error", None, io.BytesIO(body))  # type: ignore[arg-type]


def _http_400(body: bytes):
    import io
    import urllib.error
    return urllib.error.HTTPError("http://127.0.0.1:11437/api/chat", 400, "Bad Request", None, io.BytesIO(body))  # type: ignore[arg-type]


def test_an_unparsable_tool_call_in_the_final_answer_is_retried_like_malformed_output(snap, monkeypatch):
    # gpt-oss sometimes emits an invented (e.g. SQL) tool call although no tools are offered; Ollama answers HTTP 500
    bad = _http_500(b'{"error":"error parsing tool call: raw=\'SELECT * FROM inventory\', err=invalid character"}')
    seen = script(monkeypatch, [msg(tool_calls=[TOOL]), msg(""), bad, msg(final_json())])
    out = llm.run_agent("risk?", ToolBox(snap), ANSWER_SCHEMA)
    assert out["answer"]["status"] == "answered" and out["failure"] is None
    assert [(s["num_predict"], s["temperature"]) for s in seen[2:]] == [(2000, 0.0), (3000, 0.3)]


def test_unparsable_tool_calls_on_every_retry_still_give_no_answer(snap, monkeypatch):
    body = b'{"error":"error parsing tool call: raw=\'DROP TABLE x\'"}'
    script(monkeypatch, [msg(tool_calls=[TOOL]), msg(""), _http_500(body), _http_500(body), _http_500(body)])
    out = llm.run_agent("risk?", ToolBox(snap), ANSWER_SCHEMA)
    assert out["answer"] is None and "HTTPError" in out["failure"]


def test_other_model_server_errors_are_not_retried(snap, monkeypatch):
    seen = script(monkeypatch, [msg(tool_calls=[TOOL]), msg(""), _http_500(b'{"error":"model runner has unexpectedly stopped"}')])
    out = llm.run_agent("risk?", ToolBox(snap), ANSWER_SCHEMA)
    assert out["answer"] is None and len(seen) == 3


# ---- bounded tool work per run ----------------------------------------------------------------------------------------------------------

def test_one_model_message_cannot_run_an_unbounded_number_of_tools(snap, monkeypatch):
    """The step budget bounds model turns, not the calls inside a turn. Attempts are capped at MAX_TOOL_CALLS per run; the rest of an over-budget
    reply is dropped with a single record (so a huge reply cannot grow the context or the rejected list) and the run still finishes normally."""
    many = [TOOL] * (llm.MAX_TOOL_CALLS + 25)
    seen = script(monkeypatch, [msg(tool_calls=many), msg(""), msg(final_json("cannot_answer"))])
    tb = ToolBox(snap)
    out = llm.run_agent("compare everything", tb, ANSWER_SCHEMA)
    assert len(out["tool_calls"]) == llm.MAX_TOOL_CALLS and len(tb.results) == llm.MAX_TOOL_CALLS
    assert out["rejected"] == [{"tool": None, "reason": "tool call budget exhausted", "dropped": 25}] and out["failure"] is None
    replies = [json.loads(m["content"]) for m in seen[1]["messages"] if m["role"] == "tool"]
    assert len(replies) == llm.MAX_TOOL_CALLS + 1 and replies[-1] == {"error": "tool call budget exhausted"}


def test_the_tool_budget_is_shared_across_steps(snap, monkeypatch):
    script(monkeypatch, [msg(tool_calls=[TOOL] * 5), msg(tool_calls=[TOOL] * 5), msg(""), msg(final_json("cannot_answer"))])
    out = llm.run_agent("loop", ToolBox(snap), ANSWER_SCHEMA)
    assert len(out["tool_calls"]) == llm.MAX_TOOL_CALLS and [r["reason"] for r in out["rejected"]] == ["tool call budget exhausted"]


@pytest.mark.parametrize("junk", [None, {}, {"function": {"name": "nope", "arguments": {}}}, {"function": {"name": "get_stockout_risk", "arguments": {"location_id": 7}}}])
def test_rejected_and_malformed_calls_consume_the_budget_too(snap, monkeypatch, junk):
    """Unknown tools, invalid arguments and malformed calls cost nothing to run but still count, so they cannot be used to flood the context."""
    script(monkeypatch, [msg(tool_calls=[junk] * (llm.MAX_TOOL_CALLS + 10)), msg(""), msg(final_json("cannot_answer"))])
    out = llm.run_agent("flood", ToolBox(snap), ANSWER_SCHEMA)
    assert out["tool_calls"] == [] and len(out["rejected"]) == llm.MAX_TOOL_CALLS + 1
    assert out["rejected"][-1] == {"tool": None, "reason": "tool call budget exhausted", "dropped": 10} and out["failure"] is None


@pytest.mark.parametrize("bad", [{}, {"function": None}, {"function": "get_stockout_risk"}, {"function": {"arguments": {}}},
                                 {"function": {"name": ["get_stockout_risk"], "arguments": {}}}, {"function": {"name": 7}}, "get_stockout_risk", None])
def test_a_malformed_tool_call_is_one_rejected_call_not_a_failed_run(snap, monkeypatch, bad):
    script(monkeypatch, [msg(tool_calls=[bad, TOOL]), msg(""), msg(final_json())])
    tb = ToolBox(snap)
    out = llm.run_agent("question", tb, ANSWER_SCHEMA)
    assert out["failure"] is None and out["tool_calls"] == ["get_stockout_probability"] and len(tb.results) == 1       # the valid call after it still ran
    assert [r["reason"] for r in out["rejected"]] == ["malformed tool call"]


class Clock:
    """Simulated time: each tool execution advances it, so deadline behaviour is tested without sleeping."""
    def __init__(self, monkeypatch, tool_s):
        self.t, self.tool_s = 0.0, tool_s
        monkeypatch.setattr(llm.time, "perf_counter", lambda: self.t)

    def toolbox(self, snap):
        clock = self

        class SlowToolBox(ToolBox):
            def call(self, name, args):
                clock.t += clock.tool_s
                return super().call(name, args)
        return SlowToolBox(snap)


def test_the_deadline_is_checked_between_tool_calls_and_the_run_then_fails_explicitly(snap, monkeypatch):
    clock = Clock(monkeypatch, 10.0)
    seen = script(monkeypatch, [msg(tool_calls=[TOOL] * 6), msg(""), msg(final_json("cannot_answer"))])
    out = llm.run_agent("slow", clock.toolbox(snap), ANSWER_SCHEMA, deadline_s=20.0)
    assert len(out["tool_calls"]) == 2                                    # executed at t = 0 and 10; the rest would start at or after the deadline
    assert [r["reason"] for r in out["rejected"]] == ["deadline"] * 4
    assert out["answer"] is None and out["failure"].startswith("DeadlineExceeded")     # no time left for the final answer: explicit failure, no model call
    assert len(seen) == 1


def test_a_tool_that_returns_after_the_deadline_is_an_explicit_failure_not_a_silent_overrun(snap, monkeypatch):
    clock = Clock(monkeypatch, 30.0)                                      # one slow tool call: 30 s against a 25 s deadline
    seen = script(monkeypatch, [msg(tool_calls=[TOOL]), msg(final_json())])
    out = llm.run_agent("slow", clock.toolbox(snap), ANSWER_SCHEMA, deadline_s=25.0)
    assert out["answer"] is None and "returned after the deadline" in out["failure"]
    assert len(seen) == 1 and len(out["tool_calls"]) == 1                 # the model is not asked again after the overrun


def test_each_model_call_is_limited_to_what_is_left_of_the_deadline(snap, monkeypatch):
    clock = Clock(monkeypatch, 0.0)
    timeouts = []

    def fake_chat(messages, tools=None, fmt=None, num_predict=1500, timeout=180, temperature=0.0, seed=None):
        timeouts.append(timeout)
        clock.t += 20.0                                                   # each model call takes 20 simulated seconds
        return msg(tool_calls=[TOOL]) if tools else msg(final_json())
    monkeypatch.setattr(llm, "chat", fake_chat)
    out = llm.run_agent("q", clock.toolbox(snap), ANSWER_SCHEMA, deadline_s=60.0)
    assert all(t <= 180 for t in timeouts) and timeouts[0] == pytest.approx(60.0 - min(llm.FINAL_RESERVE_S, 15.0))   # tool-loop calls leave the reserve for the final answer
    assert timeouts[-1] <= 60.0 - 20.0 * (len(timeouts) - 1) + 1e-9      # the final call never gets more than the remaining time
    assert out["answer"] is not None or out["failure"].startswith("DeadlineExceeded")


def test_a_model_call_that_times_out_is_reported_as_a_deadline_failure(snap, monkeypatch):
    script(monkeypatch, [TimeoutError("timed out")])
    out = llm.run_agent("q", ToolBox(snap), ANSWER_SCHEMA, deadline_s=30.0)
    assert out["answer"] is None and out["failure"].startswith("DeadlineExceeded")


def test_the_eight_call_budget_and_malformed_calls_still_count_under_deadline_enforcement(snap, monkeypatch):
    seen = script(monkeypatch, [msg(tool_calls=[TOOL] * 5 + [{"function": None}] * 6), msg(final_json("cannot_answer"))])
    out = llm.run_agent("q", ToolBox(snap), ANSWER_SCHEMA, deadline_s=120.0)
    attempts = len(out["tool_calls"]) + sum(1 for r in out["rejected"] if r["reason"] != "tool call budget exhausted")
    assert attempts == llm.MAX_TOOL_CALLS and any(r["reason"] == "tool call budget exhausted" for r in out["rejected"]) and len(seen) >= 2

def test_thinking_mode_is_explicit_when_configured_and_unchanged_otherwise(monkeypatch):
    for model, env, expect in [("gpt-oss:20b", None, "low"), ("qwen3:8b", None, None), ("qwen3:8b", "false", False), ("qwen3:8b", "true", True),
                               ("gpt-oss:20b", "high", "high"), ("qwen3:8b", "MEDIUM", "medium"), ("qwen3:8b", "", None)]:
        monkeypatch.setattr(llm, "MODEL", model)
        if env is None:
            monkeypatch.delenv("PHARMACORTEX_THINK", raising=False)
        else:
            monkeypatch.setenv("PHARMACORTEX_THINK", env)
        assert llm.think_setting() == expect, (model, env)


@pytest.mark.parametrize("model", ["qwen3:8b", "gpt-oss:20b"])
@pytest.mark.parametrize("value", ["off", "disabled", "0", "none", "banana", "super-secret-value"])
def test_an_unrecognised_thinking_value_is_a_configuration_error_never_a_silent_default(monkeypatch, model, value):
    """"off" must not quietly leave qwen3 thinking, nor quietly pick gpt-oss's default level: the run fails with a clear reason before any request is made."""
    monkeypatch.setattr(llm, "MODEL", model)
    monkeypatch.setenv("PHARMACORTEX_THINK", value)
    with pytest.raises(llm.ConfigurationError) as e:
        llm.think_setting()
    assert value not in str(e.value) and "PHARMACORTEX_THINK" in str(e.value)


def test_an_invalid_thinking_value_fails_the_run_with_its_reason_before_any_request(snap, monkeypatch):
    monkeypatch.setenv("PHARMACORTEX_THINK", "off")
    monkeypatch.setattr(llm, "MODEL", "qwen3:8b")
    monkeypatch.setattr(llm, "HOST", "http://127.0.0.1:9")           # nothing listens: reaching the network would give a different error
    out = llm.run_agent("risk?", ToolBox(snap), ANSWER_SCHEMA)
    assert out["answer"] is None and out["failure"].startswith("ConfigurationError") and out["steps"] == 0


def test_reasoning_text_from_the_model_never_reaches_the_result_the_answer_or_the_failure(snap, monkeypatch):
    secret = "PRIVATE-CHAIN-OF-THOUGHT-7731"
    first = msg(tool_calls=[TOOL]); first["message"]["thinking"] = secret
    final = msg(final_json()); final["message"]["thinking"] = secret + " again"
    seen = script(monkeypatch, [first, msg(""), final])
    out = llm.run_agent("risk?", ToolBox(snap), ANSWER_SCHEMA)
    assert out["answer"]["status"] == "answered"
    assert secret not in json.dumps(out, default=str)                 # not in the answer, the failure, the tool log or any other returned field
    assert set(out) == {"answer", "failure", "tool_calls", "rejected", "latency_s", "tools_s", "tokens_in", "tokens_out", "steps"}
    assert seen                                                        # the loop ran; the reasoning stays inside the local message list only


def test_reasoning_text_alone_is_not_accepted_as_an_answer(snap, monkeypatch):
    thought = {"message": {"role": "assistant", "content": "", "thinking": final_json()}, "prompt_eval_count": 1, "eval_count": 1}
    script(monkeypatch, [msg(tool_calls=[TOOL]), thought, dict(thought), dict(thought), dict(thought)])
    out = llm.run_agent("risk?", ToolBox(snap), ANSWER_SCHEMA)
    assert out["answer"] is None and out["failure"]                    # a JSON answer found only in the thinking field is never used


def test_a_model_that_rejects_the_thinking_setting_gives_no_answer_and_is_not_retried(snap, monkeypatch):
    monkeypatch.setenv("PHARMACORTEX_THINK", "true")
    seen = script(monkeypatch, [_http_400(b'{"error":"\\"llama3.2:3b\\" does not support thinking"}')])
    out = llm.run_agent("risk?", ToolBox(snap), ANSWER_SCHEMA)
    assert out["answer"] is None and "HTTPError" in out["failure"] and len(seen) == 1


def test_the_thinking_setting_does_not_change_the_bounds_of_the_request(monkeypatch):
    got = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            data = json.dumps({"message": {"role": "assistant", "content": "hi"}}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data)))
            self.end_headers(); self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(llm, "HOST", f"http://127.0.0.1:{srv.server_port}")
        monkeypatch.setattr(llm, "MODEL", "qwen3:8b")
        monkeypatch.setenv("PHARMACORTEX_THINK", "false")
        llm.chat([{"role": "user", "content": "q"}], fmt={"type": "object"}, num_predict=321, temperature=0.0)
    finally:
        srv.shutdown()
    b = got["body"]
    assert b["think"] is False and b["format"] == {"type": "object"} and b["stream"] is False
    assert b["options"]["num_predict"] == 321 and b["options"]["num_ctx"] == 8192 and b["options"]["temperature"] == 0.0


def _slow_server(handler_body):
    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            handler_body(self)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_the_call_deadline_is_a_total_deadline_even_when_the_server_keeps_sending(monkeypatch):
    """A reply that arrives one byte at a time never trips an inactivity timeout; the total deadline must still hold."""
    import time

    def trickle(h):
        h.send_response(200); h.send_header("Content-Type", "application/json"); h.send_header("Content-Length", "5000"); h.end_headers()
        try:
            for _ in range(200):
                h.wfile.write(b" "); h.wfile.flush(); time.sleep(0.15)
        except OSError:
            pass

    srv = _slow_server(trickle)
    try:
        monkeypatch.setattr(llm, "HOST", f"http://127.0.0.1:{srv.server_port}")
        t0 = time.monotonic()
        with pytest.raises(TimeoutError, match="timed out"):
            llm.chat([{"role": "user", "content": "q"}], timeout=1.0)
        assert time.monotonic() - t0 < 1.8
    finally:
        srv.shutdown()


def test_a_server_that_never_answers_ends_at_the_deadline_and_the_run_reports_a_deadline_failure(snap, monkeypatch):
    import time
    srv = _slow_server(lambda h: time.sleep(5))
    try:
        monkeypatch.setattr(llm, "HOST", f"http://127.0.0.1:{srv.server_port}")
        monkeypatch.setattr(llm, "MIN_CALL_S", 0.5)
        t0 = time.monotonic()
        out = llm.run_agent("risk?", ToolBox(snap), ANSWER_SCHEMA, deadline_s=2.0)
        elapsed = time.monotonic() - t0
    finally:
        srv.shutdown()
    assert out["answer"] is None and "DeadlineExceeded" in out["failure"]
    assert elapsed < 3.2                                                   # the 2 s budget, not the 180 s per-call ceiling


def test_an_exhausted_budget_makes_no_request_at_all(snap, monkeypatch):
    seen = script(monkeypatch, [msg(final_json())])
    out = llm.run_agent("risk?", ToolBox(snap), ANSWER_SCHEMA, deadline_s=0.5)
    assert out["answer"] is None and out["failure"].startswith("DeadlineExceeded") and seen == []     # refused before any request, not after


def test_the_repair_message_says_identifiers_are_not_claim_values(monkeypatch):
    from types import SimpleNamespace
    sent = {}
    monkeypatch.setattr(llm, "chat", lambda messages, **k: sent.update(messages=messages) or {"message": {"content": "{}"}})
    llm.repair_answer("q", SimpleNamespace(results=[]), {"status": "answered"}, [{"reason": "r"}], {"type": "object"})
    last = sent["messages"][-1]["content"]
    assert "Never use part of an identifier" in last and "remove that claim" in last and "Keep the claims for the real figures" in last
