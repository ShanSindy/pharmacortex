"""Evaluation evidence for the model page: read from the committed result files (never hard-coded), with documented limitations."""
from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from .settings import ROOT

RESULTS = ROOT / "docs" / "results"
LIMITATIONS = [
    "All results are on synthetic data from one generator; they are not evidence of real-world accuracy.",
    "Forecast intervals (80% nominal): after calibrating on all pre-test history, fresh-seed coverage is 79% overall; allergy items stay under-covered (71%) and respiratory items are now over-covered (86%). The built-in fallback forecaster's bounds are not calibrated.",
    "Stockout alerts: at the validation-chosen threshold roughly 1 in 4-5 alerts precedes a stockout and about a third of stockouts are missed.",
    "The gradient-boosted model did not beat simple statistical baselines; the production forecaster is a class-aware statistical router.",
    "The AI assistant only explains tool results; unverified answers are replaced by a deterministic summary. Its evaluation is a development-set result.",
    "Recommendations are advisory and require human review; the system never places orders and gives no clinical advice.",
]


def _load(name: str) -> Any:
    f = RESULTS / name
    return json.loads(f.read_text(encoding="utf8")) if f.exists() else None


@lru_cache
def summary() -> dict[str, Any]:
    fb = _load("forecast_benchmark.json") or {"horizon": {}}
    so = _load("stockout_benchmark.json") or {}
    ai = _load("ai_eval_summary.json") or {}
    ic = _load("interval_confirmation.json")
    forecast = {}
    for h, x in fb.get("horizon", {}).items():
        forecast[f"horizon_{h}"] = {"selected_on_validation": x.get("selected_on_validation"), "test_wape": {k: v["WAPE"] for k, v in x.get("test", {}).items()},
                                    "routed_test_wape": x.get("routing", {}).get("test_WAPE"), "intervals": x.get("intervals", {})}
    return {"forecast": forecast, "forecast_seeds": fb.get("seeds"), "interval_confirmation": ic,
            "stockout": {k: so.get(k) for k in ("base_rate_test", "rule", "probabilistic", "brier_test", "calibration_test", "alerts_per_location_week_test")},
            "assistant": {k: ai.get(k) for k in ("model", "runs", "overall", "latency_s", "by_kind", "fallback_reasons")},
            "limitations": LIMITATIONS, "sources": ["docs/forecasting.md", "docs/risk.md", "docs/ai-evaluation.md"]}
