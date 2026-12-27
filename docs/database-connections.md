# Database connections under load

The application keeps at most 10 connections (5 plus 5 overflow) and waits 10 s for one. Neither figure was changed to fix what is described here.

## Rules the code follows
* **Connections are given back before long computation.** The role check ends its read, endpoints read before or after their computation, and the cold gap, expiry and record
  calculations over every series run one at a time (the anomaly ranking and forecast monitoring do not). A typed question also gives its connection back before the audit record takes one. Exceptions are listed under "Still true".
* **No connection is held across a thread hop.** Endpoints run on worker threads, and FastAPI validates their results on another one before it closes the session.
  `ReleasingRoute` (`api/routing.py`) closes the session on the endpoint's own thread. Without this, every thread can be waiting for a connection while every
  connection waits for a thread.
* **Error handling never blocks the event loop.** A pool timeout answers 503 with `Retry-After` and writes nothing to the database.

`tests/test_connection_pool.py` covers these. A new endpoint registered on the application gets `ReleasingRoute`; a router included from elsewhere must set it.

## Diagnosing
The log carries `a database connection was held for N s` (5 s or more) and `no database connection was free` with the pool's counts. Neither includes statements,
parameters, users or tokens.

## Measured (synthetic data, one developer machine, 20 threads of CPU, one server process)
Each page load is `/overview`, `/tasks/access` and `/locations` at once, against a process that has just started. Medians of three runs (single load: eight,
alternated with the unfixed code); "unfixed" is `main` at 9a04f3f, measured in the same session on the same database.

| Simultaneous page loads | Unfixed | Fixed: failed requests | Fixed: overview median / slowest | Fixed: longest hold |
|---|---|---|---|---|
| 1 | 6.0 s, no failures | 0 | 6.1 s (one run of eight took 15.0 s) | 0.5 s |
| 12 | half the requests failed, no overview succeeded; hold 52 to 58 s | 0 of 36 | 6.5 s / 7.7 s | 0.4 s |
| 60 | none of three runs completed: the measuring client's requests timed out or were dropped | 0 of 180 | 10.7 s / 15.6 s | 1.2 s |

At 60 all 10 connections were in use and up to 30 requests waited for one, without a pool timeout. The server used 14 s of processor time and peaked at 360 MiB
(at 12 loads: 8 s and 343 MiB; unfixed: 58 s and 701 MiB). A static file, which needs no database, took up to 12 s during a burst of 60 (unfixed at 12: 41 s).
These are figures for one machine, not a capacity promise.

## Still true
* The first requests after a start wait several seconds: computing every series takes about 5 s of processor time.
* A computation that fails caches nothing: each waiting request repeats it and receives its own error, one after another. Nothing bounds how long a waiter waits.
* A data load stuck on a broken network connection would hold up every first request; there is no client-side connect or keepalive limit.
* A pool timeout inside a readiness question is reported as evidence unavailable, not as 503.
* Data reseeded under a running server is served from the earlier load until a restart; only the recommendation list compares the two.
* The computation is not parallel, so a burst is served at the speed of one processor. While many requests wait, other endpoints are slower too.
* Sign-ins beyond the password verifier's limit are refused with 503 by design; that is a separate limit.
* The one load of the data after a start builds its in-memory tables while holding its connection.
* A request refused as busy after its change was committed (the follow-up read timed out) still answers 503; retrying a task creation with the same `request_id` is safe.
* `/recommendations/generate` still computes inside its write transaction and holds one connection while it does.

## Assessment of the operational surfaces (2026-12-26)
| Surface | What bounds it | How it was checked |
|---|---|---|
| Task list, handoff list | Paged; names looked up in batches | `tests/test_query_counts.py`: statement count unchanged as the listed rows grow |
| Changes since a handoff | Groups capped (carried-over tasks: all read, at most the handoff's limit); names in batches | Same file, with each of the four groups shown to grow |
| Task access | Depends on the reader's grants, not on recorded work | Same file: unchanged from one location to three |
| One task with a long history | History read in one query; names looked up in batches | Same file, for comments; many resolutions on one task are not covered |
| Team work summary (#138, #149) | Grouped queries, one snapshot | Same file, as work and as the reader's locations grow; concurrent run at 1, 12 and 60 on a 6,000-task synthetic database: all answered, peak 10 connections |
| Follow-up beside risks (#146) | One query over tasks, one over resolutions, names in one | Same file and its own statement-count test (completed investigations from one to four) |
| Recording a resolution (#144) | Task row lock, then grant: the same order as task changes | Independent review and a two-confirmations-at-once test |
| Assistant task questions (#140) | Reads through the list functions | Reading only |
| Risk computation | A lock serialises computation; no database work while holding it | Reading only; `docs/database-connections.md` above |

The query-count tests compare a smaller and a larger set of records rather than pinning numbers, so an added fixed query passes and a query per row fails
(checked by planting one in the follow-ups, the handoff list, the carried-over tasks and task access). A future lazy-loaded relationship to a small shared table
could still pass, since the same owners and medications appear at both sizes; there are no such relationships today.

Not covered: cancellation of an abandoned request (the statement timeout is the bound), lock contention beyond the two-caller tests, and memory or processor
use under sustained load. None of these figures is a capacity claim.

