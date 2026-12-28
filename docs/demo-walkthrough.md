# Demonstration walkthrough (synthetic data, local only)

Everything here runs on one machine against generated synthetic data. No real patient or pharmacy data is involved, nothing is sent anywhere, and the system never places an order: a recommendation is advice that a person accepts or rejects, and that decision is recorded for audit only. Setup commands are in `docs/operations.md`; exact PowerShell commands for an isolated demonstration database that never touches the development database are in `docs/owner-acceptance-walkthrough.md`; `PY` is `.venv/Scripts/python` on Windows or `.venv/bin/python` elsewhere.

## A ready-made synthetic operation
In Windows PowerShell write `npm.cmd` for `npm` where script files are not allowed.

```
cd frontend
npm run build
cd ..
PY tools/demo.py start     # http://127.0.0.1:8012/ ; Ctrl+C stops the server
PY tools/demo.py reset     # DELETES the demonstration, everything recorded in it and its passwords; only to start over
PY tools/dev_db.py stop    # when finished with the local database server altogether
```
`start` uses a database of its own, `pharmacortex_demo_scenario`, so it does not touch the development, test or owner-acceptance databases. Stop the server before `reset`; if you started it with `--port`, give `reset` the same one so it can tell. The first run creates it, seeds synthetic data and adds the accounts; later runs keep what was done in it. If a run was cut off partway, `start` says to `reset`.

The accounts are `demo_technician` (team member at LOC-A), `demo_supervisor` (supervises LOC-A), `demo_coordinator` (analyst, member at LOC-A and LOC-B) and `demo_admin`, with tasks that are open, claimed, overdue, escalated and finished, and one handoff to acknowledge. Each gets its own generated password, written to `.local/demo/demo_scenario_users.json` (git-ignored) and never printed. (`PY -m pharmacortex.cli demo` adds the same accounts to whatever local database is configured, if it has none.)

**Demonstration is not operation.** The command refuses a database that has any account, task, handoff or team membership, one that is not on this machine, and a
shell where secrets are mounted as in a deployment. It never overwrites an earlier password file: move or delete that one first. Do not create these accounts on a
system anyone relies on; there, create named users and grant each the locations they need. Outside this command nothing is granted by default: a new
non-administrator account sees no tasks. On Windows the password file is protected only by the permissions of the folder it is in.

If loading is interrupted it removes what it made and can be run again.

## What was actually executed (2026-12-21, main at 7c756fe)
The backend steps below were run against a real local server and the project-local dev database with synthetic data, **through the HTTP API with curl, not through the browser**: migrations (already at head), `seed` (78,840 demand rows, 18,884 lots, 6,474 purchase orders), `create-user` for an analyst, a viewer and an admin, login for all three, **Generate recommendations** (5 created), the pending list with stored readiness (1 ready, 4 ready with limitations; the limitation was the forecast-uncertainty check), the overview queue and open purchase orders (36 open orders, 5,526 units, 1 past its expected date), a viewer's review attempt (403), an analyst's accept with a note (200), a second review of the same item (409 conflict), the accepted item with reviewer and note in the list, the audit log showing `recommendation.review`, `forbidden`, `recommendations.generate` and logins, and the assistant with the local model stopped (labelled deterministic fallback: `model unavailable or failed`). The browser screens described in section 2 were exercised by the CI browser tests (Playwright and axe) on earlier commits, not by me for this walkthrough, and no screenshots were taken. The review history columns (created and reviewed times) arrive with the pull request that adds them. Evaluation reproduction commands in `docs/evaluation-reproduction.md` were not rerun for this document.

## 1. Start
```
PY tools/dev_db.py start
PY -m alembic upgrade head
PY -m pharmacortex.cli seed      # WARNING: replaces the data in this database and DELETES all tasks and their history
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

## Browser verification (where each workflow was executed)
The browser suite (`frontend/e2e/app.spec.ts`, Playwright with axe) runs in CI on every pull request against the real combined server and a seeded synthetic database. Workflows it covers: sign-in and role-based navigation; every page with axe in both themes; the forecast chart and its table alternative; generating and accepting a recommendation with the audit entry; a concurrent review conflict (another session decides first; the note is not saved; the first decision stays in the history; a viewer token is refused by the server); viewer restrictions; assistant answer labelling and the clinical refusal; sign-out; keyboard and mobile layout. Also covered (PR #87 and #85): days without a demand record shown as unknown (not zero), each stored readiness state with its label, and the runtime-unavailable fallback for a readiness question; the first two use intercepted real server responses, so they test rendering and not the full end-to-end data path. **These browser tests were executed in CI, not on the maintainer's machine**: the local development database's demo accounts were created earlier and their passwords are not stored, and they were not reset.

## 4. What not to conclude
These are synthetic benchmarks. Nothing here shows clinical validity, regulatory compliance, institutional approval or real pharmacy effectiveness.

## 5. Stop
Stop uvicorn, then `PY tools/dev_db.py stop`.

## 6. One follow-up, from evidence to audit

Start the demonstration (`PY tools/demo.py start`) and use the passwords in `.local/demo/`. Everything is at LOC-A.

1. **Evidence and risk.** Sign in as `demo_supervisor`, open **Risks**. Rows at your locations offer **Raise task**; the page states how often past alerts preceded a real stockout.
2. **Follow-up and assignment.** Choose **Raise task**, give it a title and due date, **Save task**. In the task, **Assign to** `demo_technician` and press **Assign**.
3. **Work.** Sign in as `demo_technician`, open the task under **Tasks**, choose **Claim** (it moves to in progress).
4. **Handoff.** On **Daily huddle**, choose LOC-A and **Record handoff**.
5. **Acknowledgement.** As `demo_supervisor`, acknowledge the newest handoff (the demonstration already holds an older one). The writer cannot acknowledge their own.
6. **Completion.** As `demo_technician`, **Complete** the task. The stock figures do not change. (Only an inventory discrepancy task then takes a resolution, which the
   supervisor records under *Investigation resolution*.)
7. **What changed.** The huddle's *Since the last handoff* card lists it under *Finished or cancelled since*.
8. **Audit and reporting.** `demo_admin` sees each step, and attempts refused for lack of access, on **Audit**; a stale or invalid request is not audited. The overview's *Recorded work* counts escalations, overdue tasks and unread handoffs.

![Daily huddle](screenshots/ops-huddle.png)
![Risks with follow-up](screenshots/ops-risks.png)
![Task list](screenshots/ops-tasks.png)

These steps were exercised through the HTTP API against the demonstration, not clicked through in a browser.

**Limits of this walkthrough.** Synthetic data; no clinical validation, hospital use or production deployment is claimed. A completed follow-up is shown beside the risk
row, but the alert stays as long as the data says so. Shifts are not recorded, so "since my last shift" cannot be answered, only "since the last handoff". The role
beside the user name is the account role; task authority at each location is listed separately in the sidebar (a task-team supervisor is a viewer account). The screen reader and touch behaviour was not checked on a physical device.
