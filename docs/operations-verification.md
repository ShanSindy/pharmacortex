# Operational verification and measured performance

Executed locally on **Intel(R) Core(TM) Ultra 7 265KF**, 20 logical CPUs, 31.5 GB RAM, Windows-11-10.0.26300-SP0, Python 3.14.10, PostgreSQL 16 from `tools/dev_db.py` (project-local, loopback). Synthetic data only, in disposable databases named `pharmacortex_test_*` that were dropped afterwards; the operational `pharmacortex` database was not touched and nothing was installed. Other applications may have been running, so timings vary between runs (a second run of the same script showed `/overview` at 113 ms and at 317 ms); they are descriptive, not a capacity claim. CI verifies the same behaviours in its own jobs; this document is local execution.

## Operational drill (`experiments/operational_drill.py`, result `docs/results/operational_drill.json`)
- PASS: upgrade one revision at a time to head
- PASS: database is at the newest revision
- PASS: downgrade one revision at a time to base
- PASS: upgrade to head again after a full downgrade
- PASS: recommendation generation
- PASS: every stored recommendation carries a readiness snapshot status
- PASS: concurrent reviews: one 200, the rest 409, one audit row
- PASS: a viewer cannot review (403) and the item stays pending
- PASS: audit log rows cannot be updated or deleted (runtime and owner role)
- PASS: a second active model version of the same name is refused
- PASS: backup written
- PASS: restored row counts equal the source for every table
- PASS: restored recommendations (with readiness snapshots), audit rows and users are identical
- PASS: migration revision preserved in the restored copy
- PASS: append-only protection survives the restore
- PASS: restore over an existing database and dropping the operational database are refused

Not covered by the drill: restoring into the operational database (deliberately refused by the tool and not attempted), real backups (the dump was written under `.local/backups`, then deleted), and multi-process shutdown behaviour of the deployed container.

## Windows process cleanup
The drill and the measurement script start the project-local PostgreSQL only if it is not running, never stop it themselves and never signal other processes; whoever started it stops it with `tools/dev_db.py stop` (only the project-local one). Test and application processes started by these scripts exit with them (no server was left listening: port 8000 is not used by the scripts, they drive the application in-process).

## Measured workloads (`experiments/performance_measure.py`, result `docs/results/performance_measurements.json`)
Dataset: 36 medications (including 6 intermittent specialty items), 3 locations, 730 days; 78,840 demand rows, 18,884 lots, 6,474 purchase orders; latency through the real FastAPI application (authentication, validation, SQL, serialisation) with an in-process test client, after one warm-up call.

| workload | repetitions | p50 ms | p95 ms | SQL statements per call |
|---|---|---|---|---|
| recommendation generation (all locations, incl. readiness snapshots) | 3 | 4384.8 | 4406.1 | 7 |
| inventory dashboard (/overview) | 15 | 91.4 | 124.2 | 2 |
| review queue (pending list with stored readiness) | 15 | 7.1 | 9.6 | 2 |
| recommendation list, all statuses | 15 | 6.2 | 7.2 | 2 |
| review history (accepted list: reviewer, note, review time) | 15 | 6.1 | 6.9 | 2 |
| audit history (/audit) | 15 | 5.8 | 6.3 | 2 |
| forecast for one series (/forecast) | 15 | 9.0 | 9.5 | 2 |
| stockout risks, all series (/risks/stockout) | 3 | 5.5 | 5.9 | 1 |
| assistant tool: get_stockout_probability (Monte-Carlo, computed per call here) | 15 | 41.7 | 42.8 | 0 |
| assistant tool: get_replenishment_advice | 15 | 43.9 | 45.3 | 0 |
| readiness snapshot for one recommendation | 15 | 15.5 | 16.7 | 0 |

Backup of this database (pg_dump custom format) 347 ms, restore into a new database 1032 ms (single run).

## Demonstrated bottleneck
Recommendation generation takes about 5 seconds for the 108 series, which is an analyst-triggered action, not a page load. A single profiled call attributes about 95 % of it to `stockout_probability` and about 88 % to `infer_reorder_policy` (pandas filtering on the purchase-order history) called once per series from `recommend.compute`; the same function is already memoised per loaded snapshot for the risk screens (`STATE.stockout_prob`) but the recommendation path does not use that memo. The SQL side is 7 statements per generation and 2 per read, so no database index is indicated by these measurements and none was added. A focused change that reuses the memoised probability, or caches the inferred reorder policy per series, is the evidence-backed candidate; it is not made here because it touches the recommendation path whose output is pinned by hold-outs and needs its own test and review.

Read endpoints (review queue, review history, audit history, forecast) are about 10 ms and issue 2 statements; the dashboard overview is 0.1-0.3 s; the assistant tools that run the Monte-Carlo are about 50-140 ms per call.
