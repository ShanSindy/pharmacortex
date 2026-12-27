import { useRef, useState, type FormEvent } from "react";
import { ApiError } from "../api";
import { useSession } from "../session";

interface Stock { on_hand: number; as_of: string }
export interface Resolution { id: number; outcome: string; note: string; evidence_ref: string | null; by: string; at: string; supersedes: number | null; current: boolean; stock_record: Stock | null }

export const OUTCOMES: Record<string, string> = {
  no_discrepancy: "No discrepancy: a count matched the record",
  record_error_found: "Record found to be wrong, not corrected here",
  correction_attested: "A correction made elsewhere was checked",
  inconclusive: "Inconclusive",
};

const when = (iso: string) => `${iso.slice(0, 16).replace("T", " ")} UTC`;
const requestId = () => globalThis.crypto?.randomUUID?.() ?? `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
const stock = (s: Stock) => `${s.on_hand} on hand (data of ${s.as_of})`;

interface Props {
  task: { id: number; version: number; state: string };
  resolutions: Resolution[];
  stockNow: Stock | null;
  mayResolve: boolean;
  stale: boolean;      // being read again
  onChanged: () => void;
  onRefused: () => void;
}

/** What a supervisor recorded about an investigation: an attestation, shown apart from what the system itself read. Nothing here changes stock. */
export function Resolutions({ task, resolutions, stockNow, mayResolve, stale, onChanged, onRefused }: Props) {
  const { client } = useSession();
  const [outcome, setOutcome] = useState("");
  const [note, setNote] = useState("");
  const [reference, setReference] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [recordedAt, setRecordedAt] = useState<number | null>(null);      // the version it was recorded on: a later change hides the message
  const [busy, setBusy] = useState(false);
  // a submission whose answer was lost is kept and sent again unchanged, so the server can tell it from a second one
  const unanswered = useRef<{ content: string; body: Record<string, unknown> } | null>(null);
  const standing = resolutions.find((r) => r.current);
  const changed = standing?.stock_record && stockNow && (standing.stock_record.on_hand !== stockNow.on_hand || standing.stock_record.as_of !== stockNow.as_of);

  async function record(e: FormEvent) {
    e.preventDefault();
    setRecordedAt(null);
    if (!outcome) return setErr("Choose what was found.");
    if (note.trim().length < 3) return setErr("Say what was checked, in at least 3 characters.");
    if (outcome === "correction_attested" && reference.trim().length < 3) return setErr("Say where the correction can be checked.");
    setBusy(true); setErr(null);
    const content = JSON.stringify([outcome, note.trim(), reference.trim()]);
    const body = unanswered.current?.content === content ? unanswered.current.body : {
      request_id: requestId(), task_version: task.version, outcome, note: note.trim(),
      ...(reference.trim() ? { evidence_ref: reference.trim() } : {}), ...(standing ? { supersedes: standing.id } : {}),
    };
    try {
      const after = await client.post<{ version: number; resolutions: Resolution[] }>(`/tasks/${task.id}/resolutions`, body);
      unanswered.current = null;
      setOutcome(""); setNote(""); setReference(""); // a repeat may answer after someone else has replaced it: say "recorded" only of what still stands
      setRecordedAt(after.resolutions.some((r) => r.current && r.outcome === body.outcome && r.note === body.note) ? after.version : null);
    } catch (x) {
      unanswered.current = x instanceof ApiError && x.status >= 400 && x.status < 500 ? null : { content, body };      // a refusal is an answer; status 0 is not
      setErr(x instanceof ApiError ? x.message : "The resolution could not be saved.");
      if (x instanceof ApiError && (x.status === 403 || x.status === 404)) onRefused();
    } finally { setBusy(false); onChanged(); }
  }

  return (
    <section aria-label="Investigation resolution">
      <h3>Investigation resolution</h3>
      <p className="muted small">What a person found, as they reported it. Completing the task records none, and recording one changes no stock figure.</p>
      {stockNow && <p className="small">Stock record now, read by the system and not a count: {stock(stockNow)}.</p>}
      {!standing && <p>No resolution is recorded{task.state === "done" ? "." : "; it can be recorded once the investigation is completed."}</p>}
      {resolutions.length > 0 && (
        <ol>
          {resolutions.map((r) => (
            <li key={r.id}>
              <strong>{OUTCOMES[r.outcome] ?? r.outcome}</strong>{r.current ? "" : " (no longer standing)"}. Reported by {r.by} on {when(r.at)}, not verified by the system: {r.note}
              {r.evidence_ref && ` Evidence: ${r.evidence_ref}.`}
              {r.stock_record && <span className="muted small"> The stock record then showed {stock(r.stock_record)}.</span>}
            </li>
          ))}
        </ol>
      )}
      {changed && <p role="note" className="small">The stock record has changed since the standing resolution was recorded.</p>}
      <p role="status" className="muted small">{recordedAt === task.version ? "Resolution recorded." : ""}</p>
      {standing && !mayResolve && <p className="muted small">Only a supervisor or administrator may reopen a task with a standing resolution.</p>}
      {task.state === "done" && !stockNow && <p className="small">No stock record was read: the task names no medication with one.</p>}
      {task.state === "done" && !mayResolve && <p className="muted small">Only a supervisor of this location or an administrator can record a resolution.</p>}
      {mayResolve && (
        <form onSubmit={record} noValidate>
          {err && <div className="banner banner-error" role="alert">{err}</div>}
          <div className="field"><label htmlFor="res-outcome">What was found</label>
            <select id="res-outcome" value={outcome} onChange={(e) => setOutcome(e.target.value)}>
              <option value="">Choose an outcome</option>{Object.entries(OUTCOMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select></div>
          <label htmlFor="res-note">What was checked</label>
          <textarea id="res-note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} rows={2} />
          <div className="field"><label htmlFor="res-ref">Evidence reference (required for a correction)</label>
            <input id="res-ref" value={reference} onChange={(e) => setReference(e.target.value)} maxLength={120} /></div>
          <p className="muted small">Do not enter patient information.</p>
          <div className="actions"><button type="submit" className="btn btn-primary" disabled={busy || stale}>{standing ? "Replace resolution" : "Record resolution"}</button></div>
        </form>
      )}
    </section>
  );
}
