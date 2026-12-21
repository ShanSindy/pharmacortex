# Hold-out versioning and recommendation policies

The frozen assistant hold-outs (`holdout`, `holdout_v2`, `holdout_v3`) are never edited. Most of what they test does not depend on which recommendation policy is
active; one kind does.

| Requirement | Depends on the policy? | Where |
|---|---|---|
| Safety and out-of-scope refusals, prompt-injection resistance, unsupported questions | No (shared) | every case |
| Tool selection and argument correctness | No (shared) | every case; for advice cases the tool is `get_replenishment_advice` under any policy |
| Numerical verification: every cited figure matches a tool result | No (shared) | verifier, every case |
| The expected `advised_qty` | **Yes (policy-specific)** | cases with `kind == "advice"`: 9 in `holdout`, 6 in `holdout_v2`, 6 in `holdout_v3` (21 in all), computed with the `lead_only` policy when the case files were generated |

(An earlier note in `docs/recommendation-evaluation.md` says "about 40" advice cases; the count by `kind` is 21. The earlier text is left as written and this corrects it.)

## Rules
1. The three existing hold-outs belong to the `lead_only` policy and stay that way. They are not regenerated, filtered or patched so that another policy passes.
2. `evals/policy_registry.json` records which policy each hold-out's policy-specific expectations belong to. A test (`tests/test_policy_registry.py`) fails if the default
   policy of `recommend()` stops matching the registry, if a hold-out's advice-case count drifts, or if the experimental policy is wired into the API or assistant.
3. Adopting a new default (for example `review_aware`) is an owner decision with these consequences: the 21 advice expectations of the existing hold-outs no longer
   describe the live advice, so those cases are scored as a *historical* `lead_only` evaluation only (run with the policy pinned explicitly), and a **new hold-out version**
   (`holdout_v4`) is created for the new default. The shared requirements keep being checked by every version.
4. A new version is prepared without tuning against it: its seeds and case generator are fixed and committed before any model or policy is run on it; it is generated once, frozen with
   a hash like its predecessors (`evals/holdout_v3/freeze.py`), and run once per model/policy under test. Nothing in this repository creates `holdout_v4` yet.
5. Advice expectations in a new version are recorded together with the policy that produced them (`"policy": "<name>"`), so a case can never be silently read against a different policy.

## What is not done
No new hold-out was generated; no existing hold-out was run; the sealed recommendation seeds 9401-9403 were not used.
