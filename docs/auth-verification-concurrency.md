# Login: password verification outside the account row lock

## Confirmed problem
`POST /auth/login` took `SELECT ... FOR UPDATE` on the account row and then ran Argon2id verification (about 45 ms and 64 MiB per verification here) inside that transaction. Every concurrent
attempt on one account therefore queued behind the hash, each holding a pooled connection while it waited (pool: 5 + 5 overflow, 10 s timeout). Per-source throttling (PR #51)
limits how many failures one source can make, but not how long a flood of attempts on one account ties up connections.

## Design: read, verify, lock, revalidate
1. Source pre-check (unchanged): a blocked source gets 429 before anything else.
2. Read the stored hash (no lock) and **end the transaction**, returning the connection to the pool.
3. Verify with Argon2 inside a bounded slot (`PHARMACORTEX_AUTH_VERIFY_CONCURRENCY`, default `min(4, CPUs)`, 1-64; wait 2 s) and a per-source in-flight cap (`PHARMACORTEX_AUTH_SOURCE_INFLIGHT`, default 2): a request over its source's cap is refused at once, so one address cannot hold every slot or park the framework's worker threads. No connection and no row lock is held. An unknown account verifies against a dummy hash, so every path does exactly one verification. Overload answers `503` with `Retry-After`, identical for known and unknown accounts. The verifier reports only whether the password was right and whether the stored hash is weaker than the current parameters; it never computes a new hash, so a correct guess on a locked or inactive account costs exactly what a wrong one does.
4. Take the row lock (short critical section) and **re-read the account**. Decisions use the locked row, not the snapshot:
   - hash differs from the snapshot (password changed, account created or removed): the result is discarded and the attempt is verified once more against the new state; a second mismatch answers 401 (`credentials_changed` audited, counted for the source);
   - account removed: answered and audited like an unknown account;
   - locked: 401, audited `locked` (a stale success cannot override a lockout that landed while verifying);
   - inactive or wrong password: failure counted on the locked row (`LOCKOUT_AFTER`/`LOCKOUT_MINUTES` unchanged);
   - success: counter reset, audit row staged, **commit**; then, best effort, a weaker stored hash is replaced by a current-parameter hash with `UPDATE ... WHERE id = :id AND password_hash = :old` (compare-and-set), and only then the token is signed and returned.
5. Failure paths release the request's session before the independent audit and source-throttle writes (unchanged from #51).

Argon2 parameters are untouched (`PasswordHasher()` defaults); a stored hash is upgraded only when it is weaker than the current parameters on some dimension and stronger on none (argon2-cffi's own `check_needs_rehash` also fires for stronger hashes and is deliberately not used); stronger or mixed hashes are left alone.

## Measured (this machine, real PostgreSQL and Argon2, 8 concurrent correct logins on one account)
| | single login | 8 concurrent, wall time |
|---|---|---|
| before (hash under row lock) | 0.044-0.055 s | 0.34-0.35 s (serialized) |
| after (hash outside lock, 4 slots) | 0.043-0.044 s | 0.16 s |
The row lock is now held only for the decision and commit (milliseconds). `tests/test_login_verify_outside_lock.py` asserts structurally rather than against a clock: during a held verification the pool has zero checked-out connections and `FOR UPDATE NOWAIT` on the row succeeds immediately; 14 logins held in verification (more than the pool) leave zero connections checked out. The numbers above are a single-machine measurement, not a benchmark.

## Tests (deterministic, events inside the verifier decide interleaving)
No lock/connection held while verifying; password change discards a stale success; stale failure re-verified against the new hash; deactivation; deletion (answer equals unknown user); lockout landing mid-verification; success racing failures; weak-hash upgrade and no downgrade; rehash never overwrites a concurrent password change; token signed only after commit; failing audit/commit leaves state unchanged and issues no token; bounded concurrency and uniform 503; 14 waiting logins do not exhaust the pool. Three of these fail on the previous implementation.

## Opus 5.5 security review (read-only) and what changed
High: the first version used `check_needs_rehash`, which would have replaced a *stronger* stored hash with the default one, and computed the new hash before the locked/inactive decision, doubling the time of correct guesses on refused accounts (a timing oracle around the lockout). Both fixed (see above) and covered by tests. Medium: one source could park all worker threads in the slot wait; fixed with the per-source cap and a 2 s wait. Low: an expired ORM object read after rollback on the locked path (fixed), the retry path (documented below; double-stale case tested), tests relying on a sleep (replaced). Accepted: unknown accounts verify against a current-parameter dummy hash, so an account whose stored hash has other parameters differs slightly in time (pre-existing; shrinks as hashes are upgraded); a 503 is not counted against the source.

## Security implications and limits
- A guess that goes stale (hash changed while verifying) is verified a second time, so a concurrent credential change is visible in timing to that one request; a second staleness answers 401, audited `credentials_changed`, counted for the source but not the account.
- Uniform 401 for unknown, locked, inactive, wrong password and credentials-changed paths; one verification on every path.
- A new, bounded 503 path exists under overload; it does not depend on the account. Waiting requests still occupy server threads (the framework's thread pool), not database connections.
- Lockout counting stays exact because it is done on the locked row at decision time.
- A password reset/change endpoint does not exist yet (accounts are created by the CLI); the revalidation covers any writer that changes `password_hash`, `is_active` or `locked_until`. There is no token revocation list: tokens stay valid until expiry, but `require()` re-checks the account's active state and role on every request (unchanged).
- The per-slot memory bound is slots x ~64 MiB; the default of 4 slots caps it near 256 MiB per process.
- Multiple worker processes each have their own slot limit.

## Migration
None. Environment variable `PHARMACORTEX_AUTH_VERIFY_CONCURRENCY` is optional.

## Follow-up review (second Opus 5.5 pass on the fix commit)
No material security concern was found; the earlier HIGH/MEDIUM/LOW findings were confirmed fixed. Items from that pass, handled here:
* **Shared-source availability (MEDIUM, deployment dependent)**: peers without a usable address (a reverse proxy without `PHARMACORTEX_TRUSTED_PROXIES`, a Unix socket, the test client) share one `unparsed` bucket. The per-source in-flight cap would let one client keep two requests in flight and 503 everyone else, so that bucket is exempt from the per-source cap (it is already exempt from failure throttling for the same reason). The global verifier bound still applies. Behind a proxy, set trusted proxies so real sources are distinguished.
* **Hash parameters in logs (LOW)**: a failed rehash logs only the exception type, never its text (a database error can include the password hashes used as statement parameters).
* **Rollback failure after a committed login (LOW)**: guarded; a dead connection no longer turns a committed, audited success into a 500.
* **Test gaps closed**: compare-and-set of the rehash (verified by removing the condition and watching the test fail), a failing rehash (busy slot, database error) still returns the token, slots and per-source counters released after a slot timeout and after a verifier exception, and the shared-bucket exemption.
Not changed: the argon2 variant/version is not compared when deciding to rehash (never a downgrade); a 503 does no verification and counts nothing.
