import { Badge, Icon } from "./States";

export interface Claim { text: string; value: number | null; source_id: string }
export interface AssistantResult {
  ai_generated: boolean;
  verified: boolean;
  status?: string;
  answer: string;
  claims?: Claim[];
  sources?: string[];
  fallback_reason: string | null;
  guard?: "clinical" | "action";
  as_of: string;
  tool_calls?: string[];
  rejected_claims?: unknown[];
  latency_s?: number;
  disclaimer?: string;
}

/** AI text and deterministic fallback are rendered as different, explicitly labelled regions; figures always carry their source ids. */
export function AssistantAnswer({ result }: { result: AssistantResult }) {
  if (result.ai_generated) {
    const status = result.status ?? "answered";
    return (
      <section className="answer answer-ai" aria-label="AI explanation">
        <header className="answer-head">
          <Badge tone="ai">AI explanation</Badge>
          {status === "answered" ? (
            <span className="answer-verify"><Icon name="check" /> Verified against deterministic results (data as of {result.as_of})</span>
          ) : (
            <span className="answer-verify">{status === "needs_clarification" ? "The assistant needs more detail" : "The assistant cannot answer this request"}</span>
          )}
        </header>
        <p className="answer-text">{result.answer}</p>
        {result.claims && result.claims.length > 0 && (
          <div>
            <h3 className="h-small">Figures and sources</h3>
            <ul className="claims">
              {result.claims.map((c, i) => (
                <li key={i}><span className="claim-text">{c.text}</span>{c.value !== null && !c.text.includes(String(c.value)) && <strong className="num"> {c.value}</strong>} <code>{c.source_id}</code></li>
              ))}
            </ul>
          </div>
        )}
        {result.latency_s !== undefined && <p className="muted small">Generated locally in {result.latency_s} s. Tools used: {result.tool_calls?.join(", ") || "none"}.</p>}
      </section>
    );
  }
  if (result.guard) {
    return (
      <section className="answer answer-fallback" aria-label="Policy refusal">
        <header className="answer-head">
          <Badge tone="warning">Policy refusal</Badge>
          <span className="answer-verify">{result.guard === "clinical" ? "Clinical questions are out of scope." : "The assistant is read-only and cannot take actions."} The model was not called.</span>
        </header>
        <p className="answer-text">{result.answer}</p>
      </section>
    );
  }
  return (
    <section className="answer answer-fallback" aria-label="Deterministic summary">
      <header className="answer-head">
        <Badge tone="neutral">Deterministic summary</Badge>
        <span className="answer-verify">{friendlyReason(result.fallback_reason)}</span>
      </header>
      <pre className="answer-text answer-pre">{result.answer}</pre>
      {result.fallback_reason && friendlyReason(result.fallback_reason) !== `AI was not used: ${result.fallback_reason}` && (
        <details><summary>Technical reason</summary><code className="detail">{result.fallback_reason}</code></details>
      )}
      {result.sources && result.sources.length > 0 && (
        <details>
          <summary>Sources ({result.sources.length})</summary>
          <ul className="claims">{result.sources.map((s) => <li key={s}><code>{s}</code></li>)}</ul>
        </details>
      )}
    </section>
  );
}

/** Users see a plain reason; the raw technical reason stays available behind a disclosure (and in the audit log). */
export function friendlyReason(reason: string | null): string {
  if (!reason) return "AI was not used.";
  if (reason.startsWith("model unavailable or failed")) return "AI was not used: the local model did not return a usable answer.";
  if (reason === "language model disabled") return "AI was not used: the language model is switched off (it is experimental and optional).";
  if (reason === "answered directly from the records") return "Answered directly from the records; no language model was used for this question.";
  if (reason === "assistant busy") return "AI was not used: the assistant is busy with another request.";
  return `AI was not used: ${reason}`;
}
