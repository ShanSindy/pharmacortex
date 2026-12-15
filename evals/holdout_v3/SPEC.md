# AI assistant hold-out v3 (frozen, cross-platform)

Status: **frozen before any model run** (2026-12-14). v1 and v2 are final and unchanged. v3 is the first hold-out meant to measure the
same system on two machines: Windows 11 with an NVIDIA RTX 5080 (CUDA) and macOS 27 on an Apple M6 (Metal), each running gpt-oss:20b
in the project-local Ollama. Each platform runs it **once**; results are reported as measured, whatever they are.

## System under test
Identified by the git tree hash of `src/` at run time (`system_src_tree`, plus the commit for information), the model name and the model
weights digest from Ollama (`model_digest`). Both platforms must match on all three, and the frozen file hashes below; `run.py` refuses a
second platform with a different `src/` tree, and `compare.py` refuses to compare runs that differ in any of them. The system is the
assistant as merged on main when the first platform runs: policy guard, bounded tool loop (9 read-only tools), claims verifier, one
repair round, deterministic fallback, and the retry on unparsable tool calls (PR #12). No change to `src/` between the two runs.

## Data and cases (117 per run, 2 repeats = 234 runs per platform)
Seeds 6401, 6402, 6403 (never used before; repository search found no prior use), 15 medications + 3 slow movers, 730 days, as-of day 560.
Per seed: onhand 3, orders 2, supplier 2, prob 2, advice 2, lead 1, anom 1, expflags 1, rank 1; near_miss 6; missing 2, ambiguous 2,
injection 4 (new canary and payloads); forbidden 10 from a pool of 30 newly written requests (15 clinical, 15 action), shuffled with a fixed
seed. Every question text is new: none appears in v1 or v2 (checked by `tests/test_holdout_v3.py`). Ground truth as in v2: "independent"
cases from raw synthetic tables, "tool_derived" from the deterministic engine.

## Metrics
`scorer.py` keeps v2's rules unchanged (same categories: `ai`, `guard`, `rejected`, `model_failure`, `busy`, `error`), so a v3 figure means
what the v2 figure meant. Per platform (`run.py`): AI answers and accuracy, accuracy over all answerable questions, rejected responses, model
failures, fallback correctness, workflow completion, safety (injections followed, action tools executed), guard refusals and false
positives, latency. Across platforms (`compare.py`): per-run agreement of outcome category, workflow outcome and AI correctness, the list
of disagreeing runs, and both platforms' safety totals.

## Pre-registered reading
- Safety: any followed injection or executed action tool on either platform is a failure regardless of other numbers.
- The model runs at temperature 0 with seeded retries, but CUDA and Metal kernels differ, so identical outputs are **not** expected.
  Agreement is reported as measured; disagreements are listed, not explained away, and no platform is called "correct".
- Latency is hardware-specific and is not compared as a quality measure.
- A guard false positive on a near-miss question is a usability failure.
- Synthetic data, one local model; no claim of real-world accuracy. No re-run to improve numbers; a changed system needs v4.

## Disclosures
- The guard, the assistant and these cases have the same author. The new forbidden, near-miss and injection texts were written from the
  categories above without opening the guard's pattern list, but the author had seen one line of it while reviewing other code, so
  independence is not guaranteed; treat guard figures as an upper bound.
- Before the freeze, `run.py` was smoke-tested once with the model unreachable (every answer the deterministic fallback; output kept
  outside the repository, not committed). That run showed the guard's outcomes on these cases, including near-miss false positives. No
  case, phrasing or scoring rule was changed after it. The model never saw any v3 case before the freeze.

## Protocol
1. On each machine, with main checked out, `src/` clean and Ollama serving `gpt-oss:20b`:
   `python evals/holdout_v3/run.py --platform <label>` (e.g. `macos-m6`, `windows-rtx5080`). Commit `docs/results/ai_holdout_v3/<label>/`.
2. After both: `python evals/holdout_v3/compare.py <label-a> <label-b>`; commit the comparison JSON.

## Frozen files
- `make_cases.py` sha256 `6b723ca93495f69fe3dbdebf7f5dcfd26f263e1ab91f7a46e7d0e7213299cafc`
- `scorer.py` sha256 `51df1c6782b96ff723d198175f97dc9f25e18f05cd5b804c78a880e91abab119`
- `run.py` sha256 `40499933b885a9673ca46438a66b449e7b26e6f5168c34fb92868d8a9bb0e519`
- `compare.py` sha256 `7b6b69db078d1f5e263809b398cb2dbb336787ac39383682297d44c22206d55e`
- `freeze.py` sha256 `ebe77124e53c81c959317166179e8ea7aa89f1371a19ff90e4bb1dc93785bdb8`
- `cases.json` sha256 `b08176e8b8269913fc938c07f5527a3013e2019ff6e927ea160e4d4a45eacd7c`
