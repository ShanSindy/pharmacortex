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

## What this demonstration does not show
Real data, real performance, clinical validity, regulatory compliance, TLS or deployment. The numbers are synthetic.
