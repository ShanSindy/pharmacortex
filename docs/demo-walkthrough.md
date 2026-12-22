# Demonstration walkthrough (synthetic data, local only)

Everything here runs on one machine against generated synthetic data. No real patient or pharmacy data is involved, nothing is sent anywhere, and the system never places an order: a recommendation is advice that a person accepts or rejects, and that decision is recorded for audit only. Setup commands are in `docs/operations.md`; `PY` is `.venv/Scripts/python` on Windows or `.venv/bin/python` elsewhere.

## 1. Start
```
PY tools/dev_db.py start
PY -m alembic upgrade head
PY -m pharmacortex.cli seed
PHARMACORTEX_NEW_PASSWORD=<choose> PY -m pharmacortex.cli create-user analyst1 analyst
PHARMACORTEX_NEW_PASSWORD=<choose> PY -m pharmacortex.cli create-user viewer1 viewer
PYTHONPATH=src PY -m uvicorn pharmacortex.server:app --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000/`. The local language model is optional: without it the assistant shows its labelled deterministic summary.

## 2. Recommendation review (analyst)
1. Sign in as `analyst1`; open **Replenishment recommendations**. The default filter is *Pending review*.
2. Choose **Generate recommendations**. Each row is one medication at one location with an advised quantity, computed by the deterministic reorder policy from stock, open orders, recent demand and the supplier's observed lead time.
3. Choose **Review** on a row. The review form shows *Why this quantity*: the policy (an experimental policy is labelled as such and is never presented as the active one), the observed facts, the derived calculations, the quantity steps, assumptions, uncertainty and limitations, and any missing information. "No quantity advised" is shown differently from "advise zero".
4. Enter a review note (at least 3 characters) and **Accept** or **Reject**. The decision is stored with your name and note and appears in the audit log (admin). If someone else decided first, you get a conflict message and the list refreshes; your note is not saved.
5. A viewer (`viewer1`) can read recommendations but has no Review button; the server also refuses the request (403).

## 3. Other pages worth showing
Overview (alerts for stockout and expiry risk), Forecast (interval and the history it was built from), Inventory, Anomalies, Models (registry and promotion gate, evaluation limitations), Assistant (answers explained from read-only tool results; figures are checked against the tool output, and a failed check falls back to the deterministic summary).

## 4. What not to conclude
These are synthetic benchmarks. Nothing here shows clinical validity, regulatory compliance, institutional approval or real pharmacy effectiveness.

## 5. Stop
Stop uvicorn, then `PY tools/dev_db.py stop`.
