# Owner acceptance walkthrough: isolated synthetic demonstration (Windows PowerShell)

Everything here uses generated synthetic data in a **new, disposable database** (`pharmacortex_demo`) inside the project-local PostgreSQL cluster. The existing development database `pharmacortex` is never reset, reseeded or written to. No real patient or pharmacy data is involved. Nothing is sent off the machine. Run from the repository root; `<choose-a-demo-password>` is yours to pick and exists only in that shell.

**Verification status.** Parts A, C and E were executed on 2026-12-23 (Windows 11, main `9c315e9`) through PowerShell and the HTTP API: health ok, 78,840 demand rows seeded, three users created, forecast and overview returned, 5 recommendations generated, a viewer's review refused (403), the analyst's review accepted (200), a second review refused (409), 6 audit rows (login, forbidden, recommendations.generate, recommendation.review), the assistant answering with the labelled deterministic fallback while no model was reachable, then the demo database dropped. Part B (browser screens) is covered by the CI browser suite and was **not** clicked through on this machine. Part D (model) was not run for this document.

## A. Start (application, database, users)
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
& $py -m pharmacortex.cli seed
$env:PHARMACORTEX_NEW_PASSWORD = "<choose-a-demo-password>"
& $py -m pharmacortex.cli create-user demo_admin admin
& $py -m pharmacortex.cli create-user demo_analyst analyst
& $py -m pharmacortex.cli create-user demo_viewer viewer
Remove-Item Env:PHARMACORTEX_NEW_PASSWORD
$server = Start-Process -FilePath $py -ArgumentList "-m","uvicorn","pharmacortex.server:app","--host","127.0.0.1","--port","8001" -PassThru -WindowStyle Hidden
Invoke-RestMethod http://127.0.0.1:8001/api/health                     # status: ok
```
Open `http://127.0.0.1:8001/`. (The frontend build in `frontend\dist` is served by the same process; build it once with `cd frontend; npm ci; npm run build` if it is missing.)

## B. Browser walkthrough (what to click and what you should see)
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
| 10 | AI assistant without a model | **Assistant** (labelled *Experimental* once PR #90 is merged); ask "Which medications at LOC-C are most likely to stock out this week?" | A region labelled "Deterministic summary" with the reason (model unavailable); a replenishment or readiness question gets a fixed text with no figures |

## C. The same checks through the API (no browser)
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

## D. Optional: the assistant with the local model
Only **after** the other application has confirmed it is finished with the shared runtime, and without stopping, restarting or reconfiguring that runtime or downloading any model. Stop the server (part E, first line), then restart it with the model variables set in the same shell:
```powershell
$env:PHARMACORTEX_ASSISTANT_LLM = "on"; $env:PHARMACORTEX_OLLAMA_URL = "http://127.0.0.1:11434"; $env:PHARMACORTEX_MODEL = "qwen3:8b"; $env:PHARMACORTEX_THINK = "false"   # or remove PHARMACORTEX_THINK for the model's default
$server = Start-Process -FilePath $py -ArgumentList "-m","uvicorn","pharmacortex.server:app","--host","127.0.0.1","--port","8001" -PassThru -WindowStyle Hidden
```
The first request after a runtime restart can take over a minute; later ones take seconds. Expect an AI-labelled answer whose figures carry source ids, or the labelled fallback. Treat it as experimental. The model is off unless `PHARMACORTEX_ASSISTANT_LLM=on` is set; without it every answer is the deterministic summary with the reason "language model switched off". To demonstrate the runtime-unavailable fallback, set it to `on` without the other variables (nothing listens on the default address `127.0.0.1:11437`).

## E. Safe shutdown and cleanup
```powershell
Stop-Process -Id $server.Id                                            # only the server you started
& $py -c "import sys; sys.path.insert(0, 'tools'); import dev_db; dev_db.drop_database('pharmacortex_demo')"
if (-not $clusterWasRunning) { & $py tools\dev_db.py stop }            # stop the cluster only if this walkthrough started it
Remove-Item Env:PHARMACORTEX_DATABASE_URL, Env:PHARMACORTEX_MIGRATION_DATABASE_URL
```
Do not stop the shared Ollama runtime from this walkthrough. `drop_database` refuses the protected `pharmacortex` database.

## F. Operational workflow acceptance (four demonstration roles)

Needs the discrepancy resolution, follow-up, role indicator, work summary, task link and typed question changes (#138, #140, #141, #144, #145, #146). It uses a
database of its own, `pharmacortex_demo_scenario`, served on this machine only.

```powershell
Set-Location <path to the pharmacortex checkout>
$py = ".\.venv\Scripts\python.exe"
cd frontend; npm ci; npm run build; cd ..
& $py tools\demo.py start          # http://127.0.0.1:8012/ and keeps running; Ctrl+C stops it
# in a second PowerShell window, for the generated passwords (do not copy them elsewhere):
Get-Content .local\demo\demo_scenario_users.json
# afterwards, with the server stopped:
& $py tools\demo.py reset          # drops the demonstration database and its password file
& $py tools\dev_db.py stop         # only if nothing else of yours uses this checkout's database server
```

| # | Step (who) | Do | Expected result, which is the acceptance criterion |
|---|---|---|---|
| 1 | Administrator setup (`demo_admin`) | **Team access** | `demo_technician` shows Member at LOC-A |
| 2 | Location access (`demo_admin`) | Set `demo_technician` at LOC-C to Member, **Save** | Saved, and listed under recent access changes |
| 3 | Technician sign-in (`demo_technician`) | Sign in | Header says viewer account; sidebar says member at LOC-A and LOC-C |
| 4 | Risk investigation (technician) | **Risks**; note a medication offering **Raise task** at LOC-A | Raise task appears only at the reader's locations |
| 5 | Follow-up task (technician) | **Tasks**, **New task**: LOC-A, inventory discrepancy, that medication, a title | The new task opens |
| 6 | Assignment (`demo_supervisor`) | Open it, **Assign to** `demo_technician`, **Assign** | The task shows the technician as owner |
| 7 | Shift handoff (technician) | **Daily huddle**, LOC-A, **Record handoff** | The handoff is listed with its writer |
| 8 | Completion (technician) | Open the task, **Claim** if offered, **Complete** | Done, and it says no resolution is recorded |
| 9 | Resolution (supervisor) | Choose an outcome, say what was checked, **Record resolution** | Recorded with name and time, labelled not verified; no stock figure changes |
| 10 | Supervisor review (supervisor) | **Daily huddle**, LOC-A, acknowledge the handoff; then **Risks** | The task is under finished work; the risk row shows the recorded resolution and opens the task |
| 11 | Audit (`demo_admin`) | **Audit log** | `task.assign` and `discrepancy.resolve` are listed, without the note |
| 12 | Reporting (supervisor) | **Daily huddle**, *Recorded work by location* | LOC-A counts; no figure per person |
| 13 | Assistant (supervisor) | **Assistant**: `overdue tasks at LOC-A` | An answer from recorded tasks, without a model |
| 14 | Revocation (`demo_admin`, then technician) | Set the technician to No access at LOC-A and LOC-C; the technician moves to another page and back to **Tasks** | No team, no task titles, no follow-up links |
| 15 | Phone width | Narrow the window to about 390 px: Risks, Tasks, Daily huddle, Assistant, an open task | Readable without sideways page scrolling; follow-up visible in each risk row |

**How this was checked (2026-12-26).** All fifteen steps were driven in Microsoft Edge by an automated script against a local, unmerged combination of those
branches, with an axe scan (WCAG 2.2 A and AA rules) on the screens visited: no violations and no horizontal page overflow. Step 15 used an emulated 390 px window.
That is not an owner's own walkthrough, a physical device, a screen reader or a keyboard-only review, and automated checks find only part of the accessibility problems.

![Risk rows with follow-up](screenshots/acc-risks.png)
![A recorded resolution](screenshots/acc-resolution.png)
![Daily huddle](screenshots/acc-huddle.png)
![Risk rows at phone width](screenshots/acc-mobile-risks.png)

## What this demonstration does not show
Real data, real performance, clinical validity, regulatory compliance, TLS or deployment. The numbers are synthetic.
