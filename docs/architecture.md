# PharmaCortex architecture (synthetic-data prototype)

Layers (each only trusts the one below):
1. `synth.py` - seeded synthetic generator (ground truth kept apart from observed data).
2. `forecast.py` - chronological 70/15/15 split; baselines vs HistGradientBoosting. Validation WAPE GBM 0.147 / MA28 0.152; **test GBM 0.147 vs MA28 0.138**, so the risk core uses the MA28 trailing mean.
3. `risk.py` - deterministic stockout (precision 0.20 / recall 0.53, weak, disruption driven), expiry (0.857 / 1.0), anomaly MAD (0.525 / 0.802) vs IsolationForest (0.449 / 0.879). Thresholds tuned on validation only.
4. `tools.py` - 5 read-only whitelisted tools, jsonschema-validated args, bounded output, as-of snapshot, free-text notes labelled untrusted, rejected calls logged. No shell, SQL, network, files, or purchasing.
5. `llm.py` / `workflows.py` - loopback Ollama (127.0.0.1:11437, cloud disabled); bounded tool loop (6 steps), schema-constrained answer; citations (`source_id`) verified against tool results.
No clinical advice and no autonomous inventory or purchasing actions; outputs are decision support to be checked by a person.
Reproduce: `.venv/Scripts/python experiments/evaluate_runtime.py A B` (needs `tools/ollama-start.ps1`).
