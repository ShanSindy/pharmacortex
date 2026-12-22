import { Badge } from "./States";

export interface ReadinessCheck { check: string; status: "ok" | "warning" | "blocking" | "unknown"; detail: string; effect: string }
export type Readiness =
  | { status: "assessed"; state: "ready" | "ready_with_warnings" | "not_ready"; assessed_at?: string | null; as_of?: string | null; checks: ReadinessCheck[]; assumptions: string[] }
  | { status: "not_assessed"; reason: string; assessed_at?: string | null }
  | { status: "no_evidence" | "unsupported_version" | "malformed"; detail: string };

const label = (s: string) => s.replace(/_/g, " ");
type Tone = "ok" | "warning" | "critical" | "neutral";

/** Short label and tone of the stored readiness evidence. The text always carries the meaning; the icon and tone only reinforce it. */
export function readinessSummary(r: Readiness | undefined): { text: string; tone: Tone } {
  if (!r) return { text: "No readiness evidence", tone: "neutral" };
  switch (r.status) {
    case "assessed": return r.state === "ready" ? { text: "Ready", tone: "ok" } : r.state === "ready_with_warnings" ? { text: "Ready with limitations", tone: "warning" } : { text: "Not ready", tone: "critical" };
    case "not_assessed": return { text: "Not assessed", tone: "warning" };
    case "unsupported_version": return { text: "Readiness unreadable", tone: "warning" };
    case "malformed": return { text: "Readiness unreadable", tone: "warning" };
    default: return { text: "No readiness evidence", tone: "neutral" };
  }
}

/** Filter key for the stored evidence; matches the buckets used by the overview. */
export function readinessKey(r: Readiness | undefined): string {
  if (!r || r.status === "no_evidence") return "no_evidence";
  if (r.status === "assessed") return r.state;
  return r.status === "not_assessed" ? "not_assessed" : "unreadable";
}

const CHECK_TEXT: Record<ReadinessCheck["status"], string> = { ok: "OK", warning: "Warning", blocking: "Blocking", unknown: "Unknown" };
const CHECK_TONE: Record<ReadinessCheck["status"], Tone> = { ok: "ok", warning: "warning", blocking: "critical", unknown: "neutral" };

/** Renders the readiness assessment stored when the recommendation was created. Nothing is recomputed: an old recommendation is never shown with today's data. */
export function ReadinessPanel({ readiness }: { readiness: Readiness | undefined }) {
  const s = readinessSummary(readiness);
  const r = readiness;
  return (
    <section className="readiness" aria-label="Data readiness">
      <h3>Data readiness</h3>
      <p><Badge tone={s.tone}>{s.text}</Badge> <span className="muted">Assessed when this recommendation was created. A report on the inputs, not a clinical finding; it does not change the advised quantity.</span></p>
      {(!r || r.status === "no_evidence" || r.status === "malformed" || r.status === "unsupported_version") && (
        <div className="banner banner-warning" role="note">
          {r && "detail" in r ? r.detail : "No readiness evidence is available for this recommendation."} Treat the quantity with extra care and check the inputs yourself; this is not a statement that the data are ready.
        </div>
      )}
      {r?.status === "not_assessed" && (
        <div className="banner banner-warning" role="note">Readiness could not be assessed when this recommendation was created: {r.reason}. This is not a statement that the data are ready.</div>
      )}
      {r?.status === "assessed" && (
        <>
          {r.state !== "ready" && (
            <div className="banner banner-warning" role="note" aria-label="Why this recommendation may be unreliable">
              <strong>Why this recommendation may be unreliable</strong>
              <ul>{r.checks.filter((c) => c.status !== "ok").map((c) => <li key={c.check}><strong>{label(c.check)} ({CHECK_TEXT[c.status].toLowerCase()}):</strong> {c.detail}. {c.effect}.</li>)}</ul>
            </div>
          )}
          <table className="table readiness-checks">
            <caption className="visually-hidden">Readiness checks</caption>
            <thead><tr><th scope="col">Check</th><th scope="col">Result</th><th scope="col">Observation</th></tr></thead>
            <tbody>{r.checks.map((c) => <tr key={c.check}><th scope="row">{label(c.check)}</th><td><Badge tone={CHECK_TONE[c.status]}>{CHECK_TEXT[c.status]}</Badge></td><td>{c.detail}</td></tr>)}</tbody>
          </table>
          {r.assumptions.length > 0 && <section aria-label="Readiness assumptions"><h4>Readiness assumptions</h4><ul>{r.assumptions.map((a) => <li key={a}>{a}</li>)}</ul></section>}
          {r.assessed_at && <p className="muted">Assessed {r.assessed_at} on data as of {r.as_of ?? "unknown date"}.</p>}
        </>
      )}
    </section>
  );
}
