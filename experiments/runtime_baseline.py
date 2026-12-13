"""Deterministic baseline for the synthetic pharmacy workflow (no LLM, stdlib only, seeded).
Steps: forecast retrieval -> inventory risk -> anomaly detection -> grounded summary -> structured-output validation.
All data is synthetic. Ground truth (injected anomalies, true stockouts) lets accuracy be measured honestly."""
import json
import random
import statistics
import time
import tracemalloc

SEED, DAYS, LEAD = 7, 90, 5
random.seed(SEED)
MEDS = [f"SYN-MED-{i:02d}" for i in range(1, 9)]

def make_data():
    data, truth = {}, {"anomalies": set(), "stockout": set()}
    for i, m in enumerate(MEDS):
        base = 20 + 6 * i
        series = [max(0, round(random.gauss(base, base * 0.12))) for _ in range(DAYS)]
        for d in random.sample(range(60, DAYS), 2):           # injected demand spikes
            series[d] = int(series[d] * 3.2); truth["anomalies"].add((m, d))
        on_hand = int(base * LEAD * (0.7 if i % 3 == 0 else 2.2))   # every third med is under-stocked
        expiry_days = random.choice([20, 45, 200, 400])
        if on_hand < base * LEAD: truth["stockout"].add(m)
        data[m] = {"demand": series, "on_hand": on_hand, "expiry_days": expiry_days}
    return data, truth

def forecast(series, window=28):  # forecast retrieval: trailing mean, excluding extreme spikes
    w = series[-window:]; med = statistics.median(w)
    return statistics.mean([x for x in w if x <= 2 * med] or w)

def anomalies(series, z=3.0):
    base = series[:60]; mu, sd = statistics.mean(base), statistics.pstdev(base) or 1
    return [d for d in range(60, len(series)) if (series[d] - mu) / sd > z]

def analyse(data):
    out = []
    for m, r in data.items():
        f = forecast(r["demand"][:-0 or None]); cover = r["on_hand"] / f if f else 99
        out.append({"id": m, "forecast_daily": round(f, 1), "days_of_cover": round(cover, 1),
                    "stockout_risk": cover < LEAD, "expiry_risk": r["expiry_days"] < cover and r["expiry_days"] < 60,
                    "anomaly_days": anomalies(r["demand"])})
    return out

def summarize(rows):  # grounded: every sentence cites the metric it was computed from
    return [f"{r['id']}: {r['days_of_cover']} days of cover vs {LEAD}-day lead time -> {'REVIEW reorder' if r['stockout_risk'] else 'ok'} [src:days_of_cover]" for r in rows if r["stockout_risk"]] or ["No stockout risk [src:days_of_cover]"]

SCHEMA = {"id": str, "forecast_daily": float, "days_of_cover": float, "stockout_risk": bool, "expiry_risk": bool, "anomaly_days": list}
def validate(row):
    return all(k in row and isinstance(row[k], t) for k, t in SCHEMA.items()) and set(row) == set(SCHEMA)

def run():
    data, truth = make_data(); tracemalloc.start(); t0 = time.perf_counter()
    rows = analyse(data); lines = summarize(rows); dt = (time.perf_counter() - t0) * 1000
    peak = tracemalloc.get_traced_memory()[1] / 1024
    found = {(r["id"], d) for r in rows for d in r["anomaly_days"]}
    tp = len(found & truth["anomalies"]); prec = tp / len(found) if found else 0; rec = tp / len(truth["anomalies"])
    flagged = {r["id"] for r in rows if r["stockout_risk"]}
    cited = all("[src:" in l for l in lines)
    return {"seed": SEED, "meds": len(MEDS), "latency_ms": round(dt, 3), "peak_py_kib": round(peak),
            "anomaly_precision": round(prec, 3), "anomaly_recall": round(rec, 3),
            "stockout_flagged": sorted(flagged), "stockout_truth": sorted(truth["stockout"]),
            "stockout_exact": flagged == truth["stockout"], "schema_valid": all(validate(r) for r in rows),
            "summary_all_cited": cited, "summary": lines}

if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
