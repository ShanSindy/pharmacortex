# Assistant execution isolation: what can and cannot be bounded

Follow-up to the deadline enforcement in `docs/architecture.md` ("Assistant deadline"). Question: can a tool that never returns, or a client that disconnects, be
bounded more strongly without unsafe termination or disproportionate complexity?

## What the tools are
All nine whitelisted tools (`src/pharmacortex/tools.py`) read an immutable in-memory snapshot (pandas lookups on already-loaded frames). They open no database connection, file, socket or
subprocess, take no lock shared with other requests, and their arguments are schema-validated and size-limited (500-character questions, 6000-character outputs). The only external
dependency of a run is the model server, reached through one socket call with a timeout.

## Options considered
| Option | Verdict |
|---|---|
| Kill the thread running a tool | Not possible safely in CPython (no thread kill; async exception injection can corrupt interpreter state). Rejected. |
| Run each tool in a worker thread and abandon it on timeout | Returns control but the work keeps running; repeated hangs would accumulate threads and CPU while the generation gate is released. That violates the gate's guarantee (one in-flight generation of work) and hides the overrun. Rejected. |
| Run tools in a subprocess and kill it on timeout | The only true isolation. It needs the snapshot to be shared or copied (hundreds of MB of frames for the pandas data), process start-up per call, and Windows-specific handling; disproportionate for lookups that take milliseconds. Rejected for now. |
| Cooperative cancellation (a flag the tool checks) | The tools have no loops worth interrupting; a flag would add code with nothing to cancel. Not needed today; it becomes the first step if a tool ever iterates over large data. |
| Bounded I/O | Already in place for the one I/O dependency (model call timeout = min(180 s, time left)). |
| Detect client disconnect | The endpoint is synchronous and runs in the server's thread pool; Starlette reports a disconnect only to async code that polls it. Polling would need an async wrapper around a blocking call, and then the same "abandoned work" problem applies. Not done. |

## What is guaranteed today
- The model server cannot hold a run beyond the deadline plus one socket timeout; a late tool is an explicit failure and ends the run; the gate is released only after the run function returns.
- A disconnected client's run finishes (or times out) within the budget and its result is discarded; it cannot start further work.

## Remaining limitation (accepted, documented)
A tool that never returns (an infinite loop or a pathological pandas operation) would hold its request thread and the generation gate; other questions would answer "assistant busy" with the
deterministic fallback after 5 s. Given the tool code and input bounds, this is a defect-class risk, not an attacker-reachable one (callers cannot change what a tool does, only its validated arguments).

## Recommendation
No code change now. Revisit if a tool gains unbounded work, an external call or a database query: the right fit then is a subprocess worker with a hard timeout, or cooperative checks
plus statement and lock timeouts. A regression test pins today's tool set to the no-I/O assumption (`tests/test_tool_isolation.py`).
