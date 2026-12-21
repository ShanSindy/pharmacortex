# Login: password verification outside the account row lock

## Confirmed problem
`POST /auth/login` took `SELECT ... FOR UPDATE` on the account row and then ran Argon2id verification (about 45 ms and 64 MiB per verification here) inside that transaction. Every concurrent
attempt on one account therefore queued behind the hash, each holding a pooled connection while it waited (pool: 5 + 5 overflow, 10 s timeout). Per-source throttling (PR #51)
limits how many failures one source can make, but not how long a flood of attempts on one account ties up connections.

## Design: read, verify, lock, revalidate
1. Source pre-check (unchanged): a blocked source gets 429 before anything else.
2. Read the stored hash (no lock) and **end the transaction**, returning the connection to the pool.
3. Verify with Argon2 inside a bounded slot (`PHARMACORTEX_AUTH_VERIFY_CONCURRENCY`, default `min(4, CPUs)`, 1-64; wait 10 s). No connection and no row lock is held. An unknown account verifies against a dummy hash, so every path does exactly one verification. Overload answers `503` with `Retry-After`, identical for known and unknown accounts. If the stored hash was weaker than the current parameters and the password was right, the new hash is computed here, also outside the lock.
4. Take the row lock (short critical section) and **re-read the account**. Decisions use the locked row, not the snapshot:
   - hash differs from the snapshot (password changed, account created or removed): the result is discarded and the attempt is verified once more against the new state; a second mismatch answers 401 (`credentials_changed` audited, counted for the source);
   - account removed: answered and audited like an unknown account;
   - locked: 401, audited `locked` (a stale success cannot override a lockout that landed while verifying);
   - inactive or wrong password: failure counted on the locked row (`LOCKOUT_AFTER`/`LOCKOUT_MINUTES` unchanged);
   - success: counter reset, hash upgrade applied (compare-and-set: the hash equals the snapshot because it was checked under this lock), audit row staged, **commit**, and only then is the token signed and returned.
5. Failure paths release the request's session before the independent audit and source-throttle writes (unchanged from #51).

Argon2 parameters are untouched (`PasswordHasher()` defaults); the only new behaviour is that a hash with *different* parameters is upgraded to the current ones after a successful login.

## Measured (this machine, real PostgreSQL and Argon2, 8 concurrent correct logins on one account)
| | single login | 8 concurrent, wall time |
|---|---|---|
| before (hash under row lock) | 0.044-0.055 s | 0.34-0.35 s (serialized) |
| after (hash outside lock, 4 slots) | 0.043-0.044 s | 0.16 s |
The row lock is now held only for the decision and commit (milliseconds). `tests/test_login_verify_outside_lock.py` asserts structurally rather than against a clock: during a held verification the pool has zero checked-out connections and `FOR UPDATE NOWAIT` on the row succeeds immediately; 14 logins held in verification (more than the pool) leave zero connections checked out. The numbers above are a single-machine measurement, not a benchmark.

## Tests (deterministic, events inside the verifier decide interleaving)
No lock/connection held while verifying; password change discards a stale success; stale failure re-verified against the new hash; deactivation; deletion (answer equals unknown user); lockout landing mid-verification; success racing failures; weak-hash upgrade and no downgrade; rehash never overwrites a concurrent password change; token signed only after commit; failing audit/commit leaves state unchanged and issues no token; bounded concurrency and uniform 503; 14 waiting logins do not exhaust the pool. Three of these fail on the previous implementation.

## Security implications and limits
- Uniform 401 for unknown, locked, inactive, wrong password and credentials-changed paths; one verification on every path.
- A new, bounded 503 path exists under overload; it does not depend on the account. Waiting requests still occupy server threads (the framework's thread pool), not database connections.
- Lockout counting stays exact because it is done on the locked row at decision time.
- A password reset/change endpoint does not exist yet (accounts are created by the CLI); the revalidation covers any writer that changes `password_hash`, `is_active` or `locked_until`. There is no token revocation list: tokens stay valid until expiry, but `require()` re-checks the account's active state and role on every request (unchanged).
- The per-slot memory bound is slots x ~64 MiB; the default of 4 slots caps it near 256 MiB per process.
- Multiple worker processes each have their own slot limit.

## Migration
None. Environment variable `PHARMACORTEX_AUTH_VERIFY_CONCURRENCY` is optional.
