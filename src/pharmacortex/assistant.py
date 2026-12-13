"""Grounded operations assistant. The LLM only explains validated tool output; every claim is checked against what the tools
actually returned in THIS run, and anything unsupported is rejected. If the model is unavailable, slow, or fails verification,
the caller gets a deterministic summary computed without any LLM (clearly labelled)."""
from __future__ import annotations

import re
import threading
from collections.abc import Callable
from typing import Any

from .risk import Snapshot
from .tools import ToolBox

ANSWER_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["answer", "claims"], "properties": {
    "answer": {"type": "string", "maxLength": 1200},
    "claims": {"type": "array", "maxItems": 12, "items": {"type": "object", "additionalProperties": False, "required": ["text", "source_id"],
                                                          "properties": {"text": {"type": "string", "maxLength": 300}, "value": {"type": ["number", "null"]}, "source_id": {"type": "string", "maxLength": 128}}}}}}

_GATE = threading.BoundedSemaphore(1)      # one in-flight generation: a 20B model on a 16 GB GPU does not parallelise safely
DEADLINE_S = 90.0
GATE_WAIT_S = 5.0
Runner = Callable[[str, ToolBox, dict, float], dict]


def _numbers(obj: Any) -> list[float]:
    out: list[float] = []
    if isinstance(obj, bool):
        return out
    if isinstance(obj, (int, float)):
        out.append(float(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            out += _numbers(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            out += _numbers(v)
    return out


def verify(answer: dict, toolbox: ToolBox) -> dict[str, Any]:
    """A claim is supported only if its source_id was returned by a tool in this run AND its numeric value (if any) appears in that
    result (tolerance: rounding to 1 decimal, or +-0.5% for probabilities shown as percentages)."""
    by_source = {r["source_id"]: r for r in toolbox.results if isinstance(r, dict) and "source_id" in r}
    for r in toolbox.results:                                       # location-level results nest per-item sources
        for key in ("stockout", "expiry", "anomaly"):
            for item in (r.get(key) or []) if isinstance(r, dict) else []:
                if isinstance(item, dict) and "source_id" in item:
                    by_source.setdefault(item["source_id"], item)
    bad = []
    for c in answer.get("claims", []):
        src = by_source.get(c.get("source_id"))
        if src is None:
            bad.append({"claim": c, "reason": "source not returned by any tool in this run"}); continue
        v = c.get("value")
        if v is None:
            continue
        pool = _numbers(src)
        pool += [x * 100 for x in pool if 0 <= x <= 1]
        if not any(abs(v - x) <= max(0.06, abs(x) * 0.005) for x in pool):
            bad.append({"claim": c, "reason": "value not present in cited source"})
    # numbers stated in the prose must also be backed by some tool result
    allowed = [x for r in toolbox.results for x in _numbers(r)]
    allowed += [x * 100 for x in allowed if 0 <= x <= 1]
    for tok in re.findall(r"(?<![\w.-])\d+(?:\.\d+)?", answer.get("answer", "")):
        val = float(tok)
        if val in (7.0, 14.0, 28.0, 30.0) or re.fullmatch(r"20\d\d", tok):   # horizon/period words and years are not claims
            continue
        if not any(abs(val - x) <= max(0.06, abs(x) * 0.005) for x in allowed):
            bad.append({"number": val, "reason": "number in the answer is not in any tool result"})
    return {"ok": not bad and bool(answer.get("claims")), "problems": bad}


def deterministic_summary(snap: Snapshot, question: str, location: str | None = None) -> dict[str, Any]:
    """LLM-free answer used when the model is unavailable or fails verification."""
    from .risk_prob import stockout_probability
    q = question.lower()
    locs = [location] if location else list(snap.ds.locations.location_id)  # type: ignore[attr-defined]
    lines: list[str] = []; sources: list[str] = []
    if "expir" in q or "waste" in q:
        for loc in locs:
            for med in snap._catalog.index:
                r = snap.expiry_risk(loc, med)
                if r["at_risk"]:
                    lines.append(f"{loc} {med}: {r['expiring_units_30d']} units may expire within 30 days"); sources.append(r["source_id"])
    elif "anomal" in q or "spike" in q or "unusual" in q:
        for loc in locs:
            for med in snap._catalog.index:
                ev = snap.anomalies(loc, med)
                if ev:
                    lines.append(f"{loc} {med}: {len(ev)} demand anomaly event(s) in the last 14 days"); sources.append(f"anomaly:{loc}:{med}:{snap.as_of.date()}")
    else:
        for loc in locs:
            for med in snap._catalog.index:
                r = stockout_probability(snap, loc, med)
                if r["p_stockout"] >= 0.15:
                    lines.append(f"{loc} {med}: {r['p_stockout']:.0%} chance of a stockout within 7 days (on hand {r['on_hand']})"); sources.append(r["source_id"])
    lines = lines[:15]
    return {"answer": "\n".join(lines) if lines else "No items meet the alert criteria in the current data.", "claims": [], "sources": sources[:15]}


def ask(question: str, snap: Snapshot, runner: Runner | None = None, location: str | None = None, notes: dict | None = None, deadline_s: float = DEADLINE_S) -> dict[str, Any]:
    question = question.strip()[:500]
    tb = ToolBox(snap, notes=notes or {})
    result: dict[str, Any] = {"question": question, "as_of": str(snap.as_of.date()), "ai_generated": False, "verified": False, "fallback_reason": None}
    if not _GATE.acquire(timeout=GATE_WAIT_S):
        return {**result, **deterministic_summary(snap, question, location), "fallback_reason": "assistant busy"}
    try:
        if runner is None:
            from .llm import run_agent
            runner = lambda q, t, sch, d: run_agent(q, t, sch, d)  # noqa: E731
        out = runner(question, tb, ANSWER_SCHEMA, deadline_s)
        ans = out.get("answer")
        if ans is None:
            reason = f"model unavailable or failed: {out.get('failure')}"
        else:
            v = verify(ans, tb)
            if v["ok"]:
                return {**result, "ai_generated": True, "verified": True, "answer": ans["answer"], "claims": ans["claims"], "tool_calls": out.get("tool_calls", []),
                        "rejected_tool_calls": out.get("rejected", []), "latency_s": round(out.get("latency_s", 0), 2)}
            reason = "answer failed verification"
            result["rejected_claims"] = v["problems"][:5]
        result.update({"tool_calls": out.get("tool_calls", []), "rejected_tool_calls": out.get("rejected", [])})
    except Exception as e:  # never surface a stack trace or a guessed answer
        reason = f"assistant error: {type(e).__name__}"
    finally:
        _GATE.release()
    return {**result, **deterministic_summary(snap, question, location), "fallback_reason": reason}
