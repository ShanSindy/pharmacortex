# Login abuse protection: per-source throttling (layer 2)

Layer 1 (unchanged): account lockout after 5 failures for 15 minutes, uniform 401 for every failure kind, one password verification on every path.
Layer 2 (this change, `api/throttle.py`, migration 0005): a per-**source** failure budget, checked before any account lookup or hashing.

## Behaviour
- **Source identity** is the TCP peer (`request.client.host`). `X-Forwarded-For` is read only when the peer is inside `PHARMACORTEX_TRUSTED_PROXIES` (comma-separated
  addresses/networks, default empty = never), from the right, skipping trusted hops; an unparsable entry stops the walk. A client cannot pick its identity by writing
  the header. IPv4-mapped IPv6 becomes IPv4; an IPv6 address is reduced to its /64; non-IP peers (Unix socket, test client) are the `unparsed` source, which is **never throttled** (one shared bucket would block everyone together). Several `X-Forwarded-For` header lines are joined and read as one.
- **Counting:** every failed login (unknown user, wrong password, inactive, locked) adds 1 to the source's counter with one atomic upsert in its own transaction
  (the request's rollback cannot lose it; parallel failures are all counted). Successful logins are neither counted nor do they reset the counter.
- **Blocking:** at `PHARMACORTEX_AUTH_SOURCE_MAX_FAILURES` (default 20) failures inside `..._WINDOW_MINUTES` (15) the source is blocked for `..._BLOCK_MINUTES` (15).
  A blocked source gets `429` + `Retry-After` for every login, including a correct password, **before** any lookup or hashing, so the answer does not depend on the
  username and a blocked source costs one indexed read. The audit log gets one `source_blocked` row per block (not per refused request).
- **Storage bound:** rows exist only for sources with failures; each failure deletes up to 100 expired unblocked rows; above `PHARMACORTEX_AUTH_THROTTLE_MAX_ROWS` (100,000, about 10 MB)
  the oldest unblocked row is evicted to make room (blocked rows are never evicted; if the table is full of blocked rows a new source is simply not tracked).
  Cleanup skips rows locked by a concurrent call (no deadlock). The table stores no usernames.

## Why these defaults (configurable assumptions, not standards)
20 failures per 15 minutes is four times the per-account budget, so one mistyped-password user or a few users behind one address are unaffected, while a single
host guessing or probing usernames is stopped after a few seconds of sustained attempts. They are placeholders for the owner to tune.

## Known limits (not claimed otherwise)
- **Shared addresses:** users behind one NAT share a budget; an abuser on that address can block the others for the block period.
- **Distributed attacks** from many addresses are not stopped; per-account lockout remains the only limit per name.
- **Table churn:** an attacker with 100,000+ distinct sources (for example many IPv6 /64s) can churn the table and evict other sources' counters, which resets their budget; it
  cannot block a source that has no row (an earlier design with a shared overflow row could, and was rejected after review). Blocked rows are never evicted.
- **Misconfiguration:** behind a reverse proxy with `PHARMACORTEX_TRUSTED_PROXIES` unset, every client appears as the proxy's address and shares one budget; set it. A trusted-proxy-only header yields the proxy address.
- **Account-targeted lockout is unchanged:** anyone who knows a username can still lock that account for 15 minutes from any source. This layer limits how fast one
  source can do it (20 failures per window, so it can lock at most a few accounts per window), it does not prevent it.
- The pre-check fails closed (an unreadable table fails the request); recording a failure fails open (logged, the attempt still answers 401), so a database problem cannot become a 500-versus-401 oracle.
- The failing request releases its pooled connection and the account row lock before the audit and counter writes, so a login flood does not hold two connections per request.

## Resource exhaustion
- Hashing under the row lock: the password is still verified while the user's row is locked (this keeps the failure count exact). A lock flood on one account
  holds connections while it waits (pool 5 + 5, 10 s acquisition timeout, 15 s statement timeout). The source throttle caps how many such requests one source can
  make before it is refused without hashing or locking; moving verification outside the lock is a separate change that needs its own concurrency analysis (a stale-hash
  race) and is **not** done here.
- Timing: the blocked path is much faster than other failures (no hash). That is observable only by the blocked source itself.

## Proposal, not implemented (owner decision)
Reduce account-targeted lockout by counting account failures per (account, source) with a much higher global per-account ceiling, so one source cannot lock an account
for everyone else. This changes operational security policy and needs the owner's choice of thresholds, so it is described here and left for review.
