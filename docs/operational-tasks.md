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

## Who may see and do what
A location's tasks belong to its team. Membership is a per-location grant, separate from the viewer, analyst and admin roles (which govern the rest of the application).

| Who | May |
|---|---|
| No grant for the location | nothing: its tasks are not listed, counted or opened |
| Member (grant) | read all of the location's tasks, notes and history; create, claim, comment, escalate, acknowledge; and manage tasks they own or created |
| Supervisor (grant with `--supervisor`) | also assign, release, complete, cancel, reopen and change any task of that location |
| Administrator | the same as a supervisor, at every location |

Membership is given and removed by an administrator on the **Team access** page, or by the operator with
`PY -m pharmacortex.cli grant-tasks <user> LOC-A [--supervisor]` and `revoke-tasks <user> LOC-A` (granting again without the flag removes supervision). Revoking ends reading and writing at once, including of the person's own tasks. An owner must be an active member.

A list or count covers only the caller's locations. Asking for another location is refused (403); opening or acting on a task of another location is answered exactly like
a task that does not exist (404). Both are audited. The audit log itself remains readable by administrators only, and carries no titles or notes. There is no export.
The two answers are the same; their timing and the audit entry differ, and task numbers are sequential, so they are not secret.
This is an engineering control on synthetic data, not a reviewed hospital access policy or a compliance claim.

## Follow-up from evidence
A task can be raised from a replenishment recommendation, a purchase order, or a stockout or expiry risk. For the two that are linked records, one unfinished task per
piece of evidence per location is allowed: the same order, or any recommendation for the same item (advice is regenerated under new numbers). A second attempt, and
reopening a finished task beside a newer one, is refused (409) naming the task already there. Risk figures are estimates with no record to link, so nothing is refused
for them; the form instead lists the unfinished tasks for the same item and location before saving. A task is never an inventory transaction.
When the evidence changes or resolves (an order is received, advice is regenerated, a risk no longer shows) the task is not closed or altered: a person decides, and a task
with a linked record shows that record as it stands now.

## Administering membership
Administrators see every account with its application role, whether it is active, and its access at each location; change one person's access at one location at a time; and read
the recent changes. A supervisor cannot grant anything. Nothing here changes an application role, creates or disables an account, or shows task content.
* A change states what the screen showed (`expected`). If someone else changed it meanwhile it is refused (409) and the page shows the current state.
* The user and grant rows are locked, so two changes to one person cannot both apply and a revocation waits for a task change already being committed.
* The audit entry names the administrator, the person, the location, and the access before and after, in the same transaction. Operator-command entries name no actor and no previous access.
* Removing access reports how many unfinished tasks there still name the person as owner. It does not reassign them.
* The server applies the change to the person's next request. An open tasks page is not pushed anything. A refused change makes it read the access again, so controls the
  person no longer has disappear; after losing only supervision, the management buttons stay until a change is refused or the page is reopened. An assistant answer already on screen stays until the question is asked again.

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
`GET /tasks` (filters `location`, `state`, `kind`, `priority`, `mine`, `overdue`, `escalated`, `med`; `page`, `page_size`), `GET /tasks/{id}` (with history and the linked record as it
stands now), `POST /tasks`, `POST /tasks/{id}/actions`, `GET /tasks/access`, `GET /tasks/assignees?location=`. Administrators only: `GET /admin/task-access`, `GET /admin/task-access/history`, `POST /admin/task-access`.

Overdue is judged by the server's UTC date. Inventory figures are as of the data date of the synthetic snapshot. The two are labelled separately.

## Shift handoff and daily huddle
A **handoff** copies a location's unfinished tasks (title, type, state, priority, owner, due date, whether an escalation waits) as they stood, with an optional note
under the same free-text rules. At most 200 are copied; the rest are counted. It is never edited: the runtime role may update only the two acknowledgement columns.
Writing and acknowledging need task access at the location; acknowledging is done once, by someone other than the author, and records only that it was read.
A reseed deletes handoffs with the tasks. Audit entries (`handoff.create`, `handoff.acknowledge`) carry no note or title.

Handoffs, the huddle and the overview's counts follow the same membership as tasks: only the caller's locations are listed or counted, and a handoff of another location is
answered like a missing one. The **huddle** page shows waiting escalations, overdue and urgent tasks and handoffs. It reads recorded work only and computes nothing; stock
figures stay on the overview, so an empty huddle is not a statement that all is well. An open page learns of a revoked membership at its next request; it does not poll.

**Since the last handoff** (`GET /handoffs/since?location=`) sorts the location's tasks against its latest handoff: finished since (done or cancelled), raised since and
still open, still open and listed in it, and open but not listed (reopened, left out of a full handoff, or recorded while it was being written). It is derived from the
tasks and their history as they are now, under the same membership; it shows ten of each with complete totals (finished work latest first). It says nothing about work nobody recorded, and with
no handoff it compares nothing. A task carried over from the handoff also shows how its owner, priority, state, due date or waiting escalation differ from the copy, and whether it is overdue or was reopened; changed ones are listed first. Stock risks are not compared, because no earlier copy of them is kept.

Not built: reminders, a required handoff per shift, shift definitions, or detection of a handoff nobody wrote.

## Team work summary and unowned work

`GET /tasks?unowned=true` lists unfinished tasks with no owner. Reopening a task clears its owner, so a reopened task appears there until someone takes it.
The huddle page shows them, and the task list has a **No owner** filter.

`GET /tasks/summary?location=&days=` (30 days by default, at most 90) counts recorded work per location, for the reader's locations only. It names nobody and
counts nothing per person. The huddle page shows it.

| Figure | Definition |
|---|---|
| Unfinished, no owner, overdue | Tasks open or in progress now. No owner and overdue (due date before today, UTC) are each counted among all of these. |
| Escalations waiting | Unfinished, escalated and not yet acknowledged. |
| Discrepancy follow-ups | Unfinished tasks of type inventory discrepancy. It does not count discrepancies that nobody raised a task for. |
| Raised | Tasks created in the period. |
| Completions, reopenings, cancellations | Such actions recorded in the period. A task completed twice counts twice. |
| Median days to completion | From creation to the latest completion, over tasks that are complete now and were completed in the period. **Unknown** (not zero) when there is none; under about an hour shows as less than 0.1. |
| Handoffs written (not acknowledged) | Handoffs created in the period, and how many of those nobody has acknowledged. A shift that wrote none is not detected. |


Discrepancy investigations are counted separately, again per location:

| Figure | Definition |
|---|---|
| Not finished / in progress | Inventory discrepancy tasks open or in progress now; in progress is a part of the first. |
| Completed, no resolution recorded | Done now with no standing resolution, however long ago it was completed. |
| Record found wrong, no correction checked | Standing outcome "record found to be wrong", of any age. This application cannot correct a record, so these remain to follow up. Reopening the task sets the finding aside: it then counts as not finished, and not here. |
| Investigation completions, reopenings | Such actions on discrepancy tasks in the period. |
| Standing resolutions recorded (inconclusive) | Resolutions recorded in the period that still stand. A replaced or reopened one is not counted. |
| Median days to resolution | From creation to the standing resolution, for those. **Unknown** when there is none. |

None of these measures safety, readiness or anyone's performance. A demonstration reseed deletes tasks and handoffs, and the counts with them.

## Discrepancy resolution

Four different things, kept apart: an **observed discrepancy** (a person raises an `inventory_discrepancy` task), the **investigation** (that task's work), its
**completion** (the task is done, which says nothing about what was found), and a **recorded resolution**. An actual **inventory correction** happens outside this
application: nothing here writes a stock figure or talks to another system.

| Outcome | Means |
|---|---|
| No discrepancy | A count matched the record. |
| Record found to be wrong | The record was wrong; it has not been corrected here. |
| Correction made elsewhere was checked | The person attests to having checked a correction. An evidence reference is required. |
| Inconclusive | The investigation did not settle it. |

There is no "needs escalation" outcome: a finished task cannot be escalated, so reopen it and escalate, which the huddle then shows.

- **Who.** Members of the location read resolutions. Only the location's **task supervisor or an administrator** records or replaces one, which is what confirms it (approved by
  the maintainer). What the investigator found before that is in the task's notes and is not a resolution. The same person may have done the work and confirm it; both names are shown.
- **Against what.** A resolution is recorded against the task version that was read, so a stale page is refused. Recording changes that version too, so a
  reopen or replacement from a page that had not seen the latest resolution is also refused. It also stores what the stock record showed at that
  moment (read by the system). The note and reference are the person's own report and are **not verified**.
- **History.** Rows are append-only for the application's database role. A replacement names the one it replaces. Reopening the task supersedes the standing
  resolution without altering it; once one stands, only a supervisor or administrator may reopen. A demonstration reseed deletes resolutions with their tasks.
- **Audit.** `discrepancy.resolve` records who, where, the outcome and what it replaced, never the note.

`POST /tasks/{id}/resolutions`; resolutions are returned with the task.

## Follow-up beside a risk row
The Risks page shows, for items at your own task locations, the tasks already recorded for them: restock beside stockout risk, expiry review beside expiry risk, and
an inventory discrepancy beside either. The wording is the task's own state; there is no second status. Work in progress is preferred, then other unfinished work; otherwise the latest task
completed in the last 30 days, or failing that the latest cancelled one. A completed investigation that is still outstanding (no standing resolution, or the record was found wrong) stays however old it is,
and is counted beside the task shown if that is another one. The team summary counts the same two states per task; a discrepancy task that names no medication has no
risk row, so the summary can count more than the rows show. "Reopened" marks unfinished work that was finished before. An inconclusive finding is a recorded resolution, so after 30 days it leaves the row like other finished work although the difference
may never have been explained. "None in the last 30 days" means no unfinished, outstanding or recently finished task, which is not the same as nothing to do; rows of other locations say "Not your location" and carry no information. "Newer data since it was raised" means the data date has
moved past the one the task was raised on. None of this says the risk or discrepancy has gone. `GET /tasks/follow-ups`, read only, in a fixed number of queries.

## Guided lookup
The assistant page's guided lookup "Unfinished operational tasks" lists one location's unfinished tasks as recorded now: no titles or notes, no model, read only, and only for that location's team and administrators (the same rule as the task list). 
The assistant also answers a few exact typed forms without a model: overdue tasks, unresolved tasks or issues, restocking tasks needing attention, and handoffs requiring
follow-up, each optionally "at LOC-A". The whole question must match; one word more and it is not answered from tasks. It reads through the same functions as the Tasks and
Daily huddle pages, returns only numbers, types and counts, and an answered one is audited like any question (a refused location leaves the usual refusal entry).

Further forms: discrepancies with outstanding follow-ups (unfinished discrepancy **tasks**, not discrepancies found); overdue assigned tasks; tasks missing an
owner or a due date; and what changed since the last handoff at one location. The last is the comparison the huddle page makes, needs a single location (asked
for when the reader has several), shows at most ten tasks per group and compares no stock. With no handoff recorded it says there is nothing to compare with,
not that nothing changed. "Since my last shift" is not answered: shifts are not recorded.
