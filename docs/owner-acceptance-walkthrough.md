# Owner acceptance walkthrough (Windows PowerShell, synthetic data only)

Everything runs on this machine, on generated synthetic data, in a database of its own (`pharmacortex_demo_scenario`). The server listens on `127.0.0.1` only.
Do not expose it to a network. Nothing here orders, receives or adjusts stock, and nothing is sent anywhere.

## The candidate
The candidate is the application code at the commit set in `$candidate` below, on `main`. Anything merged after it should be tests and documentation only. To
confirm what you have, both `git` commands must print nothing:

```powershell
$candidate = "0ec72dc09fefdecfb850b9dfa1c7e42dfd1e3127"
git diff --stat $candidate HEAD -- src migrations tools alembic.ini pyproject.toml requirements-lock.txt `
  frontend/src frontend/public frontend/index.html frontend/vite.config.ts frontend/tsconfig.json frontend/package.json frontend/package-lock.json
git status --short
```

## Prerequisites
* Windows 11, Git, Python 3.14 and Node.js 26 (the versions CI uses), about 2 GB of free memory, and ports 8012 and 54329 free.
* Only one checkout's project database can use port 54329 at a time. If another PharmaCortex checkout has its database running, stop it there first.
* No Docker, language model or paid service is needed.

## Build and start
```powershell
Set-Location <path to the pharmacortex checkout>
git switch main; git pull --ff-only
if (-not (Test-Path .venv)) { py -3.14 -m venv .venv }
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install --require-hashes -r requirements-lock.txt
& $py -m pip install --no-deps -e .
Push-Location frontend; npm.cmd ci; npm.cmd run build; Pop-Location
& $py tools\demo.py start          # first start creates and seeds the database; keeps running until Ctrl+C
```

`start` keeps what an earlier demonstration recorded. For fresh data, stop the server and run `& $py tools\demo.py reset` first.
**Warning: `reset` deletes the demonstration database and everything recorded in it, and it cannot be undone.** Run it only if you no longer need that data.

Write `npm.cmd`, not `npm`: where PowerShell does not allow script files (the Windows default), `npm` stops with "running scripts is disabled".

Open **http://127.0.0.1:8012/**. In a second PowerShell window, from the same folder, read the generated passwords (they exist only on this machine and are
ignored by Git; do not paste them anywhere else):

```powershell
Get-Content .local\demo\demo_scenario_users.json
Invoke-RestMethod http://127.0.0.1:8012/api/health        # status: ok
```

Sessions are held in the page's memory, so reloading the page signs you out. To have several roles open at once, use separate browser windows.

## The four roles
| Account | Account role | Task authority |
|---|---|---|
| `demo_admin` | admin | every location; manages team access |
| `demo_supervisor` | viewer | supervisor at LOC-A |
| `demo_technician` | viewer | member at LOC-A |
| `demo_coordinator` | analyst | member at LOC-A and LOC-B |

The header shows the account role; the sidebar lists task authority per location. They are different things.

## Walkthrough
| # | Step (who) | Do | Expected result, which is the acceptance criterion |
|---|---|---|---|
| 1 | Administrator setup (`demo_admin`) | **Team access** | `demo_technician` shows Member at LOC-A |
| 2 | Location access (`demo_admin`) | Set `demo_technician` at LOC-C to Member, **Save** | Saved, and listed under recent access changes |
| 3 | Technician sign-in (`demo_technician`) | Sign in | Header says viewer account; sidebar says member at LOC-A and LOC-C |
| 4 | Risk investigation (technician) | **Risks**; note a medication offering **Raise task** at LOC-A | Raise task appears only at the reader's locations; other rows say "Not your location" |
| 5 | Follow-up task (technician) | Follow **Raise task** (or **Tasks**, **New task**): LOC-A, inventory discrepancy, that medication, a title | The new task opens |
| 6 | Assignment (`demo_supervisor`) | **Tasks**, open it, **Assign to** `demo_technician`, **Assign** | The task shows the technician as owner |
| 7 | Shift handoff (technician) | **Daily huddle**, LOC-A, **Record handoff** | The handoff is listed with its writer |
| 8 | Completion (technician) | Open the task, let it finish loading, **Claim**, **Complete** | Done, and it says no resolution is recorded |
| 9 | Discrepancy confirmation (supervisor) | **Tasks**, set **Show** to All, open it, choose an outcome, say what was checked, **Record resolution** | Recorded with name and time, labelled not verified; no stock figure changes. The technician is offered no such form |
| 10 | Supervisor review (supervisor) | **Daily huddle**, LOC-A, acknowledge the handoff; then **Risks** | The task is under finished work; the risk row shows the recorded resolution and opens the task |
| 11 | Audit history (`demo_admin`) | **Audit log** | `task.assign` and `discrepancy.resolve` are listed, without the note |
| 12 | Team summaries (supervisor) | **Daily huddle**, *Recorded work by location* | LOC-A counts, including the two discrepancy tables (now, and the period); no figure per person |
| 13 | Deterministic assistant (supervisor) | **Assistant**: `overdue tasks at LOC-A` | An answer from recorded tasks, without a model |
| 14 | Permission revocation (`demo_admin`, then technician) | Set the technician to No access at LOC-A and LOC-C; the technician opens **Overview**, then **Tasks** | "In no location's task team"; no task titles and no follow-up links. A change of access shows from the next page or refused action, not instantly |
| 15 | Phone width (`demo_supervisor`) | Narrow the window to about 390 px: Overview, Risks, Tasks, Daily huddle, Assistant, an open task | Readable without sideways page scrolling; follow-up visible in each risk row |
| 16 | Keyboard only | First, as `demo_admin`, give `demo_technician` Member at LOC-A and LOC-C again. Then sign out and repeat steps 3 to 10 using Tab, Shift+Tab, Enter, Space and arrow keys | Every control is reachable and shows where focus is; the first Tab stop after sign-in is **Skip to content** |

## Shut down and clean up
```powershell
# Ctrl+C in the window running demo.py, then:
# Only if you are finished with what you recorded: reset permanently deletes the demonstration database and its password file. Otherwise skip it.
& $py tools\demo.py reset
& $py tools\dev_db.py stop         # only if nothing else of yours is using this checkout's database server
```

## How this was checked (2026-12-27)
In a new clone of the candidate the install commands above were run (with `npm.cmd`), and the demonstration was started with `tools/demo.py`, reset and stopped.
Automated scripts then drove Microsoft Edge: steps 1 to 15; targeted checks of leaving a page during a save, stale task details, access withdrawn or a task changed
by someone else, and keyboard focus after saving and asking; and a keyboard-only pass. All passed. Axe scans (WCAG 2.2 A and AA rules) of the screens visited in
steps 1 to 15 reported no violations and no page overflowed sideways. Step 15 used an emulated 390 px window.

This is **not** your own walkthrough, a physical phone, or a screen reader. Announcements were checked only by reading the text of the page's live regions.
Automated checks find only part of the accessibility problems.

## Known limitations of the candidate
| Behaviour | Status |
|---|---|
| In the new-task form at desktop width, the Title box sits beside the Note label | Cosmetic; fix proposed in #153, not merged |
| After saving team access, the saved box can show its earlier value for a moment until the list is read again | Minor, not fixed |
| A new assistant answer is focused but is not itself a live region | Minor, not checked with a screen reader |
| A task save that answers after the next page has appeared does not show its "recorded" message there | By design of the fix; the task is saved |
| A change of access shows from the next page or refused action, not instantly | By design |
| With 60 people reading the work summary at once on the test machine, 95% of answers arrived within 0.8 s (0.6 s before discrepancy counts were added) | Accepted for this candidate |
| Recording a resolution says what a person concluded. It may be inconclusive, or a record found wrong and not yet corrected | By design |
| An upgraded database cannot be rolled back without loss or a manual start-up step ([migration 0008](deployment.md#migration-0008-discrepancy-resolutions-upgrade-and-rollback)) | Documented |

## Screens
![Risk rows with follow-up](screenshots/acc-risks.png)
![A recorded resolution](screenshots/acc-resolution.png)
![Daily huddle](screenshots/acc-huddle.png)
![Recorded work by location](screenshots/acc-summary.png)
![Deterministic assistant](screenshots/acc-assistant.png)
![Risk rows at phone width](screenshots/acc-mobile-risks.png)

## What this demonstration does not show
Real data, real performance, clinical validity, regulatory compliance, TLS or deployment. The numbers are synthetic.

# Appendix: earlier checks of the overview, forecast, replenishment and assistant

These use a different disposable database (`pharmacortex_demo`) and port 8001, and are not needed for the walkthrough above.

**Verification status.** Parts A, C and E were executed on 2026-12-23 (Windows 11, main `9c315e9`) through PowerShell and the HTTP API: health ok, 78,840 demand rows seeded, three users created, forecast and overview returned, 5 recommendations generated, a viewer's review refused (403), the analyst's review accepted (200), a second review refused (409), 6 audit rows (login, forbidden, recommendations.generate, recommendation.review), the assistant answering with the labelled deterministic fallback while no model was reachable, then the demo database dropped. Part B (browser screens) is covered by the CI browser suite and was **not** clicked through on this machine. Part D (model) was not run for this document.

### A. Start (application, database, users)
```powershell
Set-Location <path to the pharmacortex checkout>
$py = ".\.venv\Scripts\python.exe"
$env:PYTHONPATH = "src"
$clusterWasRunning = (& $py tools\dev_db.py status) -eq "running"      # remember whether you started it
& $py tools\dev_db.py start                                            # project-local PostgreSQL on 127.0.0.1:54329; re-applies roles only
& $py -c "import sys; sys.path.insert(0, 'tools'); import dev_db; dev_db.ensure_database('pharmacortex_demo')"
$env:PHARMACORTEX_DATABASE_URL = (& $py -c "import sys; sys.path.insert(0, 'tools'); import dev_db; print(dev_db.uri('pharmacortex_demo'))")
$env:PHARMACORTEX_MIGRATION_DATABASE_URL = (& $py -c "import sys; sys.path.insert(0, 'tools'); import dev_db; print(dev_db.uri('pharmacortex_demo', owner=True))")
& $py -m alembic upgrade head
# WARNING: seed replaces the data in pharmacortex_demo and deletes its tasks and history. Skip it if you want to keep what is there.
& $py -m pharmacortex.cli seed
$env:PHARMACORTEX_NEW_PASSWORD = "<choose-a-demo-password>"
& $py -m pharmacortex.cli create-user demo_admin admin
& $py -m pharmacortex.cli create-user demo_analyst analyst
& $py -m pharmacortex.cli create-user demo_viewer viewer
Remove-Item Env:PHARMACORTEX_NEW_PASSWORD
$server = Start-Process -FilePath $py -ArgumentList "-m","uvicorn","pharmacortex.server:app","--host","127.0.0.1","--port","8001" -PassThru -WindowStyle Hidden
Invoke-RestMethod http://127.0.0.1:8001/api/health                     # status: ok
```
Open `http://127.0.0.1:8001/`. (The frontend build in `frontend\dist` is served by the same process; build it once with `cd frontend; npm.cmd ci; npm.cmd run build` if it is missing.)

### B. Browser walkthrough (what to click and what you should see)
| # | Topic | Do | Expect |
|---|---|---|---|
| 1 | Authentication | Sign in as `demo_analyst`. A wrong password shows the same message as an unknown user. | The overview opens; sign-out clears the session |
| 2 | Inventory dashboard | **Overview**, then **Inventory** | Stockout and expiry alerts with probabilities, balances by location, open purchase orders |
| 3 | Demand history | **Forecast**, choose LOC-A / MED-001 | A history chart with a table alternative; a day with no record is shown as "no record", not as zero |
| 4 | Forecast generation | Same page | An 80% interval, the method and model version (the built-in fallback forecaster is labelled as uncalibrated) |
| 5 | Replenishment recommendations | **Replenishment**, choose **Generate recommendations** | Pending rows with an advised quantity from the default `lead_only` policy |
| 6 | Readiness evidence and structured explanation | **Review** on a row | "Why this quantity" (policy, facts, calculation steps, assumptions) and "Data readiness" stored when the recommendation was created; "no quantity advised" differs from "advise zero" |
| 7 | Human review | Enter a note (3 characters or more) and **Accept** | The row leaves the pending list; the decision and your name are stored; no order is placed |
| 8 | Audit history | Sign out; sign in as `demo_admin`; **Audit** | `login`, `recommendations.generate`, `recommendation.review` (a refusal shows as `forbidden`) |
| 9 | Roles | Sign in as `demo_viewer` | No Review button; the server also refuses the request |
| 10 | AI assistant without a model | **Assistant** (labelled *Experimental*); ask "Which medications at LOC-C are most likely to stock out this week?" | A region labelled "Deterministic summary" with the reason (model unavailable); a replenishment or readiness question gets a fixed text with no figures |

### C. The same checks through the API (no browser)
```powershell
$base = "http://127.0.0.1:8001/api"; $pw = "<choose-a-demo-password>"
function Login($u) { (Invoke-RestMethod -Method Post -Uri "$base/auth/login" -ContentType "application/json" -Body (@{username=$u; password=$pw} | ConvertTo-Json)).access_token }
$ha = @{Authorization = "Bearer $(Login demo_analyst)"}; $hv = @{Authorization = "Bearer $(Login demo_viewer)"}; $had = @{Authorization = "Bearer $(Login demo_admin)"}
Invoke-RestMethod "$base/overview" -Headers $ha | Select-Object as_of, review_queue
Invoke-RestMethod "$base/forecast/LOC-A/MED-001" -Headers $ha | Select-Object method, horizon_days, interval_80
Invoke-RestMethod -Method Post "$base/recommendations/generate" -Headers $ha                     # created: 5
$id = (Invoke-RestMethod "$base/recommendations" -Headers $ha).items[0].id
try { Invoke-RestMethod -Method Post "$base/recommendations/$id/review" -Headers $hv -ContentType "application/json" -Body '{"decision":"accepted","note":"viewer attempt"}' } catch { "viewer -> HTTP $([int]$_.Exception.Response.StatusCode)" }   # 403
Invoke-RestMethod -Method Post "$base/recommendations/$id/review" -Headers $ha -ContentType "application/json" -Body '{"decision":"accepted","note":"demo review"}'   # status accepted
try { Invoke-RestMethod -Method Post "$base/recommendations/$id/review" -Headers $ha -ContentType "application/json" -Body '{"decision":"rejected","note":"second review"}' } catch { "second -> HTTP $([int]$_.Exception.Response.StatusCode)" }   # 409
(Invoke-RestMethod "$base/audit" -Headers $had).items | Select-Object -First 6
Invoke-RestMethod -Method Post "$base/assistant/ask" -Headers $ha -ContentType "application/json" -Body '{"question":"Which medications at LOC-C are most likely to stock out this week?"}' | Select-Object ai_generated, fallback_reason
```

### D. Optional: the assistant with the local model
Only **after** the other application has confirmed it is finished with the shared runtime, and without stopping, restarting or reconfiguring that runtime or downloading any model. Stop the server (part E, first line), then restart it with the model variables set in the same shell:
```powershell
$env:PHARMACORTEX_ASSISTANT_LLM = "on"; $env:PHARMACORTEX_OLLAMA_URL = "http://127.0.0.1:11434"; $env:PHARMACORTEX_MODEL = "qwen3:8b"; $env:PHARMACORTEX_THINK = "false"   # or remove PHARMACORTEX_THINK for the model's default
$server = Start-Process -FilePath $py -ArgumentList "-m","uvicorn","pharmacortex.server:app","--host","127.0.0.1","--port","8001" -PassThru -WindowStyle Hidden
```
The first request after a runtime restart can take over a minute; later ones take seconds. Expect an AI-labelled answer whose figures carry source ids, or the labelled fallback. Treat it as experimental. The model is off unless `PHARMACORTEX_ASSISTANT_LLM=on` is set; without it every answer is the deterministic summary with the reason "language model switched off". To demonstrate the runtime-unavailable fallback, set it to `on` without the other variables (nothing listens on the default address `127.0.0.1:11437`).

### E. Safe shutdown and cleanup
```powershell
Stop-Process -Id $server.Id                                            # only the server you started
# WARNING: the next line permanently deletes pharmacortex_demo and everything recorded in it. Skip it if you want to keep it.
& $py -c "import sys; sys.path.insert(0, 'tools'); import dev_db; dev_db.drop_database('pharmacortex_demo')"
if (-not $clusterWasRunning) { & $py tools\dev_db.py stop }            # stop the cluster only if this walkthrough started it
Remove-Item Env:PHARMACORTEX_DATABASE_URL, Env:PHARMACORTEX_MIGRATION_DATABASE_URL
```
Do not stop the shared Ollama runtime from this walkthrough. `drop_database` refuses the protected `pharmacortex` database.
