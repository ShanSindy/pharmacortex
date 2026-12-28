"""Local, in-process assistant observability: counters and duration histograms with a fixed, bounded label set.

What it records: how long a question took in total, waiting for the generation gate, in model generation and in tools; how many tool calls were attempted,
executed and rejected (by a fixed reason class); and how each question ended (answered, fallback classes, guard, busy). What it never records: question text,
model output, tool arguments or results, usernames, medication or location identifiers, or free-form error text. Every label value comes from the closed sets
below; anything else is mapped to `other`, so the number of series cannot grow with traffic or with attacker-chosen input. Nothing is sent anywhere: the data
live in this process and are read through the admin-only `/assistant/metrics` endpoint. They reset on restart and are per process."""
from __future__ import annotations

import threading
from typing import Any

BUCKETS_S = (0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0, 120.0)
OUTCOMES = ("answered", "answered_after_repair", "answered_from_records", "unsupported_form", "needs_clarification", "guard_refused", "disabled", "busy", "model_failed",
            "deadline", "verification_failed", "error")
# fallback reasons the application itself writes, mapped to their outcome
_APP_REASONS = {"language model disabled": "disabled", "assistant busy": "busy", "answered directly from the records": "answered_from_records",
                "the question is not one of the supported forms": "unsupported_form", "the question does not say which item or location": "needs_clarification",
                "the question does not say which period": "needs_clarification"}
REJECT_REASONS = ("not_whitelisted", "invalid_arguments", "malformed", "budget_exhausted", "deadline", "other")
DURATIONS = ("total", "queue_wait", "model", "tools")
_REASON_MAP = {"not whitelisted": "not_whitelisted", "invalid arguments": "invalid_arguments", "malformed tool call": "malformed",
               "tool call budget exhausted": "budget_exhausted", "deadline": "deadline"}


def classify(result: dict[str, Any]) -> str:
    """Closed outcome class of one finished question. Looks only at flags and the fixed-prefix fallback reason, never at free text beyond that prefix."""
    if result.get("guard"):
        return "guard_refused"
    if result.get("ai_generated") and result.get("verified"):
        return "answered_after_repair" if result.get("repaired") else "answered"
    reason = str(result.get("fallback_reason") or "")
    if reason in _APP_REASONS:
        return _APP_REASONS[reason]
    if reason.startswith("model unavailable or failed: DeadlineExceeded"):
        return "deadline"
    if reason.startswith("model unavailable or failed"):
        return "model_failed"
    if reason == "answer failed verification":
        return "verification_failed"
    return "error"


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.outcomes = dict.fromkeys(OUTCOMES, 0)
            self.rejections = dict.fromkeys(REJECT_REASONS, 0)
            self.calls = {"attempted": 0, "executed": 0, "rejected": 0}
            self.counts = dict.fromkeys(DURATIONS, 0)
            self.sums = dict.fromkeys(DURATIONS, 0.0)
            self.buckets = {d: [0] * (len(BUCKETS_S) + 1) for d in DURATIONS}

    def observe(self, kind: str, seconds: float) -> None:
        if kind not in self.counts or not (seconds == seconds) or seconds < 0:
            return
        i = next((i for i, b in enumerate(BUCKETS_S) if seconds <= b), len(BUCKETS_S))
        self.counts[kind] += 1; self.sums[kind] += seconds; self.buckets[kind][i] += 1

    def record(self, result: dict[str, Any], total_s: float, queue_wait_s: float | None = None, tools_s: float = 0.0) -> None:
        outcome = classify(result)
        executed = len(result.get("tool_calls") or [])
        rejected = result.get("rejected_tool_calls") or []
        with self._lock:
            self.outcomes[outcome] += 1
            self.calls["executed"] += executed; self.calls["rejected"] += len(rejected); self.calls["attempted"] += executed + len(rejected)
            for r in rejected:
                reason = r.get("reason") if isinstance(r, dict) else None
                key = _REASON_MAP.get(reason, "other") if isinstance(reason, str) else "other"
                self.rejections[key] += 1
            self.observe("total", total_s)
            if queue_wait_s is not None:
                self.observe("queue_wait", queue_wait_s)
            if outcome in ("answered", "answered_after_repair", "verification_failed", "deadline", "model_failed") and result.get("latency_s") is not None:
                self.observe("tools", max(0.0, tools_s)); self.observe("model", max(0.0, float(result["latency_s"]) - tools_s))

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            total = sum(self.outcomes.values())
            fallback = total - self.outcomes["answered"] - self.outcomes["answered_after_repair"] - self.outcomes["guard_refused"]
            return {"scope": "this process since start; local only; no text, identifiers or credentials are recorded", "bucket_upper_bounds_s": list(BUCKETS_S),
                    "questions": total, "outcomes": dict(self.outcomes), "fallback_rate": round(fallback / total, 4) if total else None,
                    "tool_calls": dict(self.calls), "tool_rejections": dict(self.rejections),
                    "durations": {k: {"count": self.counts[k], "sum_s": round(self.sums[k], 3), "buckets": list(self.buckets[k])} for k in DURATIONS}}


METRICS = Metrics()
