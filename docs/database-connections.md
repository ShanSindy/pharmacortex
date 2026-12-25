# Database connections under load

The application keeps at most 10 connections (5 plus 5 overflow) and waits 10 s for one. Neither figure was changed to fix what is described here.

## Rules the code follows
* **Connections are given back before long computation.** The role check ends its read, endpoints read before or after their computation, and the cold analytics over
  every series run once at a time. A typed question also gives its connection back before the audit record takes one. Exceptions are listed under "Still true".
* **No connection is held across a thread hop.** Endpoints run on worker threads, and FastAPI validates their results on another one before it closes the session.
  `ReleasingRoute` (`api/routing.py`) closes the session on the endpoint's own thread. Without this, every thread can be waiting for a connection while every
  connection waits for a thread.
* **Error handling never blocks the event loop.** A pool timeout answers 503 with `Retry-After` and writes nothing to the database.

`tests/test_connection_pool.py` covers these. A new endpoint registered on the application gets `ReleasingRoute`; a router included from elsewhere must set it.

## Diagnosing
The log carries `a database connection was held for N s` (5 s or more) and `no database connection was free` with the pool's counts. Neither includes statements,
parameters, users or tokens.

## Measured (synthetic data, one developer machine, 20 threads of CPU, one server process)
Each page load is `/overview`, `/tasks/access` and `/locations` at once, against a process that has just started.

| Simultaneous page loads | Before | After: failed | After: all done in | After: longest hold |
|---|---|---|---|---|
| 12 | no overview succeeded; longest hold 56 s; static files waited 60 s | 0 | 6.2 s | 0.3 s |
| 30 | the measuring client gave up after 60 s | 0 | 8.0 s | 0.4 s |
| 60 | the same | 0 | 11.4 s | 0.8 s |
| 120 | not run | 0 | 18.9 s | 0.9 s |

With the data already computed, 60 page loads finish in 8.8 s (about 20 requests a second); the unfixed code still timed out at 30. These are figures for one machine,
not a capacity promise.

## Still true
* The first requests after a start wait several seconds: computing every series takes about 5 s of processor time.
* The computation is not parallel, so a burst is served at the speed of one processor. While many requests wait, other endpoints are slower too.
* Sign-ins beyond the password verifier's limit are refused with 503 by design; that is a separate limit.
* The one load of the data after a start builds its in-memory tables while holding its connection.
* A request refused as busy after its change was committed (the follow-up read timed out) still answers 503; retrying a task creation with the same `request_id` is safe.
* `/recommendations/generate` still computes inside its write transaction and holds one connection while it does.
