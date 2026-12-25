# Operational tasks

Who is following up on what, for nonclinical pharmacy operations. First slice of [workflow-management-proposal.md](workflow-management-proposal.md). Synthetic data only; the
workflow is invented and is not any organisation's procedure.

## What a task is, and is not
A task has a location, a type, a priority set by a person, a title, an optional due date, medication, and pointer to a recommendation or purchase order. **It changes nothing
else**: completing it does not mean stock was received, an order was placed, a recommendation was decided or a risk went away. There are no patient fields, and medication
preparation queues are out of scope because they depend on patient orders.

Types: restocking, supply shortage, inventory discrepancy, equipment or operations, supplier follow-up, expiry review, other.

## Lifecycle
`open` to `in_progress` (claim) or `cancelled`. `in_progress` to `open` (release), `done` or `cancelled`. An assigned open task can also be released. `done` and `cancelled` return to `open` only by reopening, with a reason.
A task in progress always has an owner (enforced by the database). An escalation is a separate flag with a reason, acknowledged by a different person; acknowledging is not completing.

## Who may do what
| Action | Allowed |
|---|---|
| Read | every signed-in user, at every location (as for all other records here) |
| Create, claim, comment, escalate, acknowledge | a task grant for the location, or administrator |
| Assign, release, complete, cancel, reopen, change priority or due date | the owner, the creator or an administrator, **and** a grant for the location |

Grants are separate from the viewer, analyst and admin roles, default to none, and are given by the operator:
`PY -m pharmacortex.cli grant-tasks <user> LOC-A` and `revoke-tasks`. Revoking stops further changes, including to the person's own tasks. An owner must be active and
have access to the location.

## Consistency
* Each change locks the row and compares the `version` the caller read; a mismatch is a 409. A comment does not change the version.
* Creation carries a client-chosen `request_id`, unique per creator. An identical retry returns the same task; the same id with any different detail is a 409 naming
  the task already recorded. Actions carry no request id: a comment retried after a lost response appears twice.
* Revocation and deactivation apply to requests that have not yet passed the check; the grant is locked while a change commits.
* The history event and the audit entry are written in the transaction that changes the task. The audit entry never contains titles or notes.
* The runtime database role cannot update, delete or truncate history directly. It can delete a task, which removes that task's history; only the reseed does so.

## Free text, retention and reseeding
Titles (120 characters) and notes (500) cannot be validated for content; the page says never to enter patient information. A note typed by mistake can only be removed by a
database administrator acting as the schema owner. There is no archive or retention schedule: tasks stay until the next `cli seed`, which **deletes all tasks and their
history** because identifiers such as `MED-001` or a purchase order number can then mean something else. Grants and the audit log are kept.

## API
`GET /tasks` (filters `location`, `state`, `kind`, `priority`, `mine`, `overdue`, `escalated`; `page`, `page_size`), `GET /tasks/{id}` (with history and the linked record as it
stands now), `POST /tasks`, `POST /tasks/{id}/actions`, `GET /tasks/access`, `GET /tasks/assignees?location=`.

Overdue is judged by the server's UTC date. Inventory figures are as of the data date of the synthetic snapshot. The two are labelled separately.

## Shift handoff and daily huddle
A **handoff** copies a location's unfinished tasks (title, type, state, priority, owner, due date, whether an escalation waits) as they stood, with an optional note
under the same free-text rules. At most 200 are copied; the rest are counted. It is never edited: the runtime role may update only the two acknowledgement columns.
Writing and acknowledging need task access at the location; acknowledging is done once, by someone other than the author, and records only that it was read.
A reseed deletes handoffs with the tasks. Audit entries (`handoff.create`, `handoff.acknowledge`) carry no note or title.

The **huddle** page shows waiting escalations, overdue and urgent tasks and the handoffs, for one location or all. It reads recorded work only and computes nothing;
stock figures stay on the overview, so an empty huddle is not a statement that all is well.

Not built: reminders, a required handoff per shift, shift definitions, or detection of a handoff nobody wrote.
