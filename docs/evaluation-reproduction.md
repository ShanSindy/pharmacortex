# Reproducing the evaluations

All commands run from the repository root on synthetic data; `PY` is the project virtual environment's Python. Results land in `docs/results/` (use `--out` to write elsewhere and keep earlier evidence). Figures in the documents come from these files; the documents state each evaluation's limits.

| Evaluation | Command | Document |
|---|---|---|
| Forecast benchmark (5 seeds, h = 1, 7, 14) | `PYTHONPATH=src PY experiments/forecast_benchmark.py` | docs/forecasting.md |
| Interval confirmation (fresh seeds, run once) | `experiments/interval_confirmation.py` (already run; do not rerun to tune) | docs/forecasting.md |
| Replenishment closed-loop replay | `PYTHONPATH=src PY experiments/reco_longitudinal.py [--role development] [--expiry] [--scenario standard\|extended\|sweep] [--candidate NAME ...]` (several minutes per run) | docs/recommendation-evaluation.md |
| Slices and paired comparisons | `PY experiments/reco_slices.py <results.json>`, `PY experiments/reco_compare.py <results.json> --a A --b B` | docs/recommendation-evaluation.md |
| Assistant scope guard (offline, no model) | `PY evals/assistant_guard/run.py` | docs/assistant-guard-evaluation.md |
| Assistant grounded-answer evaluation (needs a local model) | `PY evals/ai_eval.py --seeds 2026,11,12 --repeats 2 --out <new dir>` | docs/ai-evaluation.md |

Rules that keep the evidence honest: roles are separated (development, validation, sealed hold-out); the sealed hold-out and the frozen assistant hold-outs run once and refuse to run again; earlier result files are never overwritten (corrections are appended); a run that was examined is development evidence, not independent confirmation. Seeds, versions and settings are written into each result file. Runs are deterministic for a given seed and code version; timing figures depend on the machine.

## Model switch

The assistant calls a real model only when asked to. The evaluation harnesses under `evals/holdout*` are left as they were frozen and call `assistant.ask` without that choice, so reproducing a model run with them now needs `PHARMACORTEX_ASSISTANT_LLM=on`; without it every case is answered by the deterministic fallback. `evals/ai_eval.py` sets the choice itself.
