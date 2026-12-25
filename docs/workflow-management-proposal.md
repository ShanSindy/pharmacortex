# Operational workflow management: product and architecture proposal

Status: **proposal for review. Nothing here is implemented.** It concerns operational coordination between staff, not clinical decision support. All workflows are
invented for a synthetic pharmacy; none reproduces a real organisation's procedure.

## The problem
PharmaCortex says what needs attention (risks, gaps, open orders, recommendations awaiting review). It records nothing about who is dealing with it. Staff would
still track that elsewhere, and the next shift could not tell "seen and handled" from "not noticed".

## What exists to build on
| Existing | Use |
|---|---|
| `users` with roles viewer, analyst, admin | ownership. There is **no per-location permission**: every signed-in user sees every location |
| `audit_log` | who did what. It is a record of actions, not the state of a task, and should not be used as one |
| Recommendation review (`pending` to `accepted`/`rejected`, row lock, note) | the pattern for a small, checked state change |
| Guided lookups and the overview | the facts a task or huddle points to |
| Snapshot data date | says how old the facts were when someone acted |

## Scope by requested area
| Area | Proposal | Phase |
|---|---|---|
| Outstanding tasks | A task with title, location, owner, due time, state and history | 1 |
| Ownership and completion tracking | Part of the task: claim, hand over, complete with a note | 1 |
| Restocking coordination | A task linked to a recommendation or open order. **It never creates, changes or sends an order** | 1 |
| Issue escalation | A task flagged for a named role or person, with a reason; acknowledged separately from completion | 2 |
| Shift handoff | A note per location and shift that lists open tasks as they stood, plus free text, acknowledged by the next person | 2 |
| Daily huddle | A read-only page: today's overview figures, open and overdue tasks, unacknowledged escalations. No new table | 3 |
| Medication preparation queue | **Not proposed.** A preparation queue is driven by patient orders, which this project must not hold. A queue of non-patient restocking work is covered by tasks | none |

## Data model (phase 1)
```
task        id, location_id, med_id?, kind (restock | check_records | follow_up | other), title, source_kind?, source_id?, source_data_date?,
            state (open | in_progress | done | cancelled), owner?, due_at?, created_by, created_at, version
task_event  id, task_id, at, actor, from_state?, to_state?, from_owner?, to_owner?, note?          (append only)
```
* `source_*` points at the record that prompted the task. The task stores the pointer and the data date, **not a copy of the figure**; the page reads the current value
  through the existing shared services and says when it has changed or can no longer be assessed.
* States: `open` to `in_progress` or `cancelled`; `in_progress` to `open`, `done` or `cancelled`. `done` and `cancelled` are final; a recurrence is a new task.
* No computed priority or score. A due time and an explicit escalation are set by people.
* Completing a task says a person finished their work. It does not mean the underlying risk is gone, and the page must not imply it.

## API and permissions
* Read: viewer. Create, claim, update own task: a new permission to decide on (reusing `analyst` would give floor staff recommendation review as well).
* Reassign or cancel another person's task: admin, or the task's creator.
* Every write sends the `version` it read; a mismatch returns 409 (two people claiming one task).
* Each write adds a `task_event` and an audit entry in the same transaction.
* No deletion through the application.

## Risks
| Risk | Treatment |
|---|---|
| Patient information typed into free text | no patient fields, short length limits, on-screen statement of synthetic data only. Free text **cannot** be made safe by validation; this is the main reason to keep scope small |
| Tasks mistaken for orders or clinical instructions | wording, no order actions, no medication-administration kinds |
| A stale task list trusted as complete | show data date and "no tasks recorded" rather than "nothing to do" |
| Alerts turned into tasks automatically | not proposed: it produces noise and implies a threshold nobody approved |
| Scope growth into a general ticket system | the phases below, each reviewed before the next |

## Delivery
1. **Phase 1:** `task` and `task_event`, API, one Tasks page, "create task" from an overview row. Migration with downgrade; tests for permissions, transitions,
   concurrent claims and history.
2. **Phase 2:** escalation and handoff.
3. **Phase 3:** huddle page.

The assistant stays read-only throughout: it may list tasks through a guided lookup and can never create or change one.

## Decisions needed before any code
1. Is this within the project's purpose, or a separate product?
2. Which role may work tasks: a new one, or an existing one?
3. Is location-level permission required first?
4. Should free text exist at all in phase 1, or only fixed kinds with a short title?
