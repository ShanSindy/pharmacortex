# Operational workflow management: product and architecture proposal

Status: **proposal for review. Nothing here is implemented.** It concerns operational coordination between staff, not clinical decision support. All workflows are
invented for a synthetic pharmacy; none reproduces a real organisation's procedure.

## The problem
PharmaCortex says what needs attention (risks, gaps, open orders, recommendations awaiting review). Beyond the reviewer and note on a recommendation, it records nothing about who is dealing with it. Staff would
still track that elsewhere, and the next shift could not tell "seen and handled" from "not noticed".

## What exists to build on
| Existing | Use |
|---|---|
| `users` with roles viewer, analyst, admin | ownership. There is **no per-location permission**: every signed-in user sees every location |
| `audit_log` | who did what. It is a record of actions, not the state of a task, and should not be used as one |
| Recommendation review (`pending` to `accepted`/`rejected`, row lock, note) | the pattern for a small, checked state change |
| Guided lookups and the overview | the facts a task or huddle points to |
| Snapshot data date | says how old the facts were when someone acted |

## Decisions taken for the first implementation
The maintainer asked for a narrow, nonclinical first implementation. The choices below were made by the engineering work and are open to change at review.

| Question | Decision |
|---|---|
| In scope for this project? | Yes, as operational coordination only |
| Which role may work tasks? | No new rank in viewer < analyst < admin. A **per-location task grant**, given by an operator, makes a user a member of that location's task team. Administrators cover every location. So floor staff need not also get recommendation review |
| Location permission first? | Yes, for reading and writing, denied by default (changed at maintainer review, 2026-12-25: reading was first left open). Supervision is a flag on the grant |
| Free text? | A short title and short notes, under the rules in "Free text" below |

## Scope by requested area
| Area | Proposal | Slice |
|---|---|---|
| Outstanding tasks | A task with title, location, kind, priority, owner, due date, state and history | 1 |
| Ownership and completion tracking | Claim, assign, release, complete, cancel, reopen with a reason | 1 |
| Escalation | A flag with a reason, acknowledged by a different person, separate from completion | 1 |
| Restocking coordination | A task that points to a recommendation or order. **It never creates, changes or sends an order.** Accepting a recommendation is not an order either, and completing a task changes neither the recommendation, the order nor stock | 1 |
| Shift handoff | A record per location listing the unfinished tasks as they stood, plus a short note, acknowledged by a different person | 2 |
| Daily huddle | A read-only page over tasks, escalations, handoffs and the existing overview figures. No new table | 2 |
| Medication preparation queue | **Not proposed.** A preparation queue is driven by patient orders, which this project must not hold | none |

## Data model
```
task_grant   user_id, location_id                                   (who may write tasks where)
task         id, location_id, med_id?, kind, priority, title, state, owner?, due_date?,
             recommendation_id?, po_id?, source_data_date?, escalation fields, created_by, created_at, updated_at, version
task_event   id, task_id, at, actor, action, from_state?, to_state?, owner?, note?          (no update, no delete by the application)
handoff      id, location_id, note, items (task id, title, state, priority, owner, due date as they stood), created_by/at, acknowledged_by/at   (slice 2)
```
* Kinds: restock, supply shortage, inventory discrepancy, equipment, supplier follow-up, expiry review, other. Priority is set by a person. Nothing is computed or scored.
* States: `open` to `in_progress` or `cancelled`; `in_progress` to `open`, `done` or `cancelled`; `done` or `cancelled` back to `open` only by reopening, with a reason.
  `in_progress` requires an owner and `open` may have a proposed one or none. The database enforces the first rule.
* A task stores a pointer to the record that prompted it and the data date at that moment, **not a copy of any figure**. A page may show the current value, with its own
  data date, beside the task's date. It cannot say that a value *changed*, because no earlier value is kept.

## Reseeding
`cli seed` replaces the whole synthetic world, and identifiers such as `MED-001` or a purchase order number can then mean something else. Tasks and handoffs are
therefore **deleted by a reseed**, with the recommendations, as part of the same transaction. Task grants are operator configuration, like user accounts, and are
kept; they name a location without a foreign key and have no effect where that location does not exist. The audit log is kept.
The browser-test setup reseeds the development database, so this applies there as well.

## Two dates that must not be mixed
Inventory figures are as of the **data date** of the synthetic snapshot. Task timestamps and "overdue task" use the **server's UTC date**. Pages label both, and an
overdue task is never merged with an overdue purchase order, which is measured against the data date.

## Permissions and concurrency
* Read, create, claim, comment, escalate: a grant for the task's location, or administrator.
* Change the owner, complete or release: the current owner, the creator, a supervisor of the location or an administrator. Any of the last three can take back a task whose owner is gone.
* An owner must be an active user who may work tasks at that location. A task never changes location.
* Every write sends the `version` it read. The row is locked, the version compared, and a mismatch returns 409.
* Each write adds a `task_event` and an audit entry in one transaction. Creation carries a client-chosen request id, so a repeated submission does not create a second task.
* No API route deletes a task or changes an event. The migration must revoke UPDATE, DELETE and TRUNCATE on events from the runtime role, which otherwise gets
  them by default. The role keeps DELETE on tasks because a reseed needs it, and deleting a task removes its events.

## Free text
Title and notes are short and carry an on-screen statement that only synthetic, non-patient information belongs there. Validation **cannot** make free text safe.
Text is never copied into the audit log and never returned by the assistant. Events cannot be edited by the application, so removing a single note typed by mistake needs
a database administrator acting as the schema owner; that limit is accepted for synthetic data and would not be for real use.

## Risks
| Risk | Treatment |
|---|---|
| Patient information typed into free text | no patient fields, short limits, the statement above. This is the main reason to keep scope small |
| Tasks mistaken for orders or clinical instructions | wording, no order actions, no medication-administration kinds |
| A stale or empty task list trusted as complete | show the data date and "no tasks recorded" rather than "nothing to do" |
| Alerts turned into tasks automatically | not proposed: it produces noise and implies a threshold nobody approved |
| Scope growth into a general ticket system | the slices above, each reviewed before the next |

## Delivery
1. **Slice 1:** grants, tasks, events, escalation, restocking pointers, API and a Tasks page. Migration with downgrade; tests for permissions, transitions,
   concurrent claims, duplicate submissions, history and privileges.
2. **Slice 2:** handoff and huddle.

The assistant stays read-only throughout: it may list tasks through a guided lookup, without their free text, and can never create or change one.
