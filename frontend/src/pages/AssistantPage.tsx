import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "../api";
import { useSession } from "../session";
import { GuidedQuery } from "../components/GuidedQuery";
import { LocationSelect, PageHeader } from "../components/Page";
import { AssistantAnswer, type AssistantResult } from "../components/AssistantAnswer";
import { ErrorBanner, Icon } from "../components/States";

const EXAMPLES = ["Which medications are at highest stockout risk at LOC-C?", "What is the forecast for MED-001 at LOC-A?", "Are there demand anomalies at LOC-B in the last 14 days?", "What is the lead time for supplier SUP-2?", "What order quantity is advised for MED-001 at LOC-A?", "Was the data ready when the recommendation for MED-002 at LOC-B was made?", "Which tasks are overdue at LOC-A?", "Which restocking tasks need attention?", "Which handoffs require follow-up?"];

export default function AssistantPage() {
  const { client } = useSession();
  const [q, setQ] = useState("");
  const [loc, setLoc] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [history, setHistory] = useState<{ q: string; r: AssistantResult }[]>([]);
  const ref = useRef<HTMLTextAreaElement>(null);
  const latest = useRef<HTMLHeadingElement>(null);
  // The pressed Ask button is disabled while waiting, which drops keyboard focus: take the reader to the outcome, unless they have since gone to something else.
  const asked = useRef<HTMLButtonElement>(null);
  const idle = () => document.activeElement === document.body || document.activeElement === asked.current;
  useEffect(() => { if (history.length && idle()) latest.current?.focus(); }, [history]);
  useEffect(() => { if (err && idle()) ref.current?.focus(); }, [err]);

  async function ask(e: FormEvent) {
    e.preventDefault();
    const question = q.trim();
    if (question.length < 3) { setErr("Enter a question of at least 3 characters."); ref.current?.focus(); return; }
    setBusy(true); setErr(null);
    try {
      const r = await client.post<AssistantResult>("/assistant/ask", { question, location: loc || null });
      setHistory((h) => [{ q: question, r }, ...h].slice(0, 10)); setQ("");
    } catch (x) { setErr(x instanceof ApiError ? x.message : "The assistant request failed."); } finally { setBusy(false); }
  }

  return (
    <div className="page">
      <PageHeader title="Operations assistant">
        Ask about stock, forecasts, risks, anomalies and suppliers. Answers come from read-only tools. A local language model is optional and off unless enabled; when it is on, every figure it gives is checked against the deterministic results.
        If the model is off or unavailable, or its answer cannot be verified, you get a deterministic summary instead.
      </PageHeader>
      <GuidedQuery />
      <h2>Ask a supported question</h2>
      <p className="muted small">Only set forms are understood, like the examples below. Anything else, including a question with an extra condition, is declined rather than guessed at.</p>
      <div className="banner banner-info"><Icon name="info" /> <strong>Experimental.</strong> The language-model assistant is optional and measured only on synthetic data; it can decline or fall back to a deterministic summary. The rest of PharmaCortex does not depend on it.</div>
      <div className="banner banner-info"><Icon name="info" /> Not clinical advice. The assistant cannot change inventory, place orders or give dosing guidance.</div>
      <form className="card ask" onSubmit={ask} aria-busy={busy}>
        <label htmlFor="question">Question</label>
        <textarea id="question" ref={ref} rows={3} value={q} onChange={(e) => setQ(e.target.value)} maxLength={500} aria-describedby="q-help" />
        <p id="q-help" className="muted small">{q.length}/500 characters. Answers can take several seconds when the language model is enabled.</p>
        <div className="toolbar">
          <LocationSelect value={loc} onChange={setLoc} id="aloc" />
          <button type="submit" ref={asked} className="btn btn-primary" disabled={busy}>{busy ? "Working…" : "Ask"}</button>
        </div>
        <div className="examples"><span className="muted small">Examples:</span>{EXAMPLES.map((x) => <button key={x} type="button" className="chip" onClick={() => { setQ(x); ref.current?.focus(); }}>{x}</button>)}</div>
      </form>
      {err && <ErrorBanner message={err} />}
      <div aria-live="polite">{busy && <p className="state state-loading" role="status"><span className="spinner" aria-hidden="true" />Checking tools and verifying the answer…</p>}</div>
      {history.map((h, i) => (
        <article key={history.length - i} className="qa">
          <h2 className="h-small" tabIndex={-1} ref={i === 0 ? latest : undefined}>Q: {h.q}</h2>
          <AssistantAnswer result={h.r} />
          {h.r.disclaimer && <p className="muted small">{h.r.disclaimer}</p>}
        </article>
      ))}
    </div>
  );
}
