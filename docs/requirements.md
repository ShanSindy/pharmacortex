# PharmaCortex requirements (v0.1, synthetic data only)

**Problem:** pharmacy operations lose money and service through stockouts, expiry waste and undetected demand/data anomalies, and staff lack explainable, auditable early warnings.

**Users (simulated):** pharmacy operations manager, inventory buyer, pharmacy technician. No patient-facing use. No clinical decisions.

## Functional
- F1 Demand forecasting per location x medication (7-day mean daily demand), with statistical baselines and ML, evaluated chronologically.
- F2 Stockout risk: days of cover vs replenishment time; flags with reasons.
- F3 Expiry risk: FEFO projection of lots expiring unsold within 30 days.
- F4 Anomaly detection: demand spikes/outages in the last 14 days.
- F5 Grounded explanations: a language model may explain validated results only; every figure cites a `source_id`.
- F6 Evaluation and lifecycle: reproducible benchmark, model/version registry, drift checks (planned).
## Non-functional / safety
- N1 Synthetic data only; no patient, employer or clinical data; no diagnoses, dosing or treatment advice.
- N2 No autonomous ordering or inventory changes; any action is a recommendation for a human to review.
- N3 Application AI runs through a whitelist of read-only, schema-validated tools; no shell, SQL, filesystem, credentials or network.
- N4 Retrieved text and tool output are untrusted data.
- N5 Numbers come from deterministic code; the LLM must not invent values, sources or suppliers.
- N6 Local-only inference; $0 running cost.
## Honesty constraint
Results are **synthetic benchmark** results. They show the method works on simulated data with injected, known faults. They are not evidence of real-world effectiveness.
