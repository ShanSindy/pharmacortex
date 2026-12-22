# Readiness evidence stored with a recommendation

Status: implemented in `feat/recommendation-readiness-snapshots`. Report-only: nothing here changes a recommendation, its quantity, or who may review it.

## Problem
`reco_readiness.assess()` reports whether the inputs behind a recommendation are present, recent and consistent, but its result was never stored. A reviewer saw the quantity and its explanation, not whether the history was short, the inventory stale or the supplier lead time assumed. Recomputing it later from today's data would describe today, not the moment the advice was made.

## Design
* **Where**: `Recommendation.rationale["readiness"]` (a JSON key in the existing column). No table, column or migration was added, so there is nothing to upgrade or downgrade and old rows stay valid. The snapshot is written in the same `INSERT` and commit as the recommendation and the audit row, so they succeed or fail together (tested with a failing audit write).
* **Content** (`reco_readiness.snapshot`): `schema_version` (1), `status`, `state`, `assessed_at` (UTC, wall clock), `as_of`, `readiness_version`, every check from `assess()` (inventory observation, demand history, stock-out censoring, supplier lead time, outstanding orders, expiry information, forecast uncertainty), the non-ok checks as `limitations`, the thresholds used, assumptions, `report_only`, `requires_human_review`. It is the existing assessment unchanged; no second calculation exists. It contains no patient data.
* **States shown to a reviewer** (`reco_readiness.read_snapshot`, returned as `readiness` on `GET /recommendations`):
  | status | meaning |
  |---|---|
  | `assessed` + `state` ready / ready_with_warnings / not_ready | assessed when the recommendation was created |
  | `not_assessed` | the assessment itself failed at creation; recorded with a reason, the failure is logged, creation is not blocked |
  | `no_evidence` | a recommendation created before snapshots existed: unknown, never treated as ready, never recomputed |
  | `unsupported_version` | a snapshot layout this version does not understand |
  | `malformed` | stored content that fails validation; only whitelisted fields of valid snapshots are passed on |
* **Not done on purpose**: no backfill (a fabricated historical assessment would be false evidence); no change to eligibility (a `not_ready` recommendation is still created and reviewable; making it ineligible is a policy decision for the owner); no new warning types (demand sparsity, censoring, stale inputs and supplier limits are reported exactly as `assess()` computes them, nothing more).

## Limits
* The snapshot reflects the thresholds configured at creation (defaults: conservative assumptions, not pharmacy standards).
* Recommendations are only created for items with demand history; "no history" produces no recommendation and therefore no snapshot.
* Zero-quantity advice is not stored by default (`only_nonzero`), so it has no snapshot either.
