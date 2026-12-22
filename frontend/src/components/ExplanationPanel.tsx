import { Badge } from "./States";

interface Fact { name: string; value: unknown; unit: string; source: string }
interface Step { step: string; value: unknown; rule?: string; applied?: boolean }
export interface Explanation {
  version: number;
  policy: { name: string; experimental: boolean; note: string } | null;
  observed_facts: Fact[];
  derived_calculations: Fact[];
  assumptions: string[];
  recommendation: { advised_quantity: number | null; unit: string; action: string; why: string; quantity_steps: Step[]; requires_human_review: boolean };
  missing_information: { input: string; detail: string; effect: string }[];
  uncertainty: { note?: string; p_stockout_7d?: number; demand_variance?: number };
  limitations: string[];
}

const label = (s: string) => s.replace(/_/g, " ");
const show = (v: unknown) => (typeof v === "number" ? String(Math.round(v * 100) / 100) : String(v));

function Facts({ title, rows }: { title: string; rows: Fact[] }) {
  if (rows.length === 0) return null;
  return (
    <section aria-label={title}>
      <h4>{title}</h4>
      <dl className="kv">{rows.map((f) => <div key={f.name}><dt>{label(f.name)}</dt><dd><span className="num">{show(f.value)}</span> {f.unit} <span className="muted">({f.source})</span></dd></div>)}</dl>
    </section>
  );
}

/** Renders the structured explanation stored with a recommendation. It displays the stored calculation; nothing is recomputed here. */
export function ExplanationPanel({ explanation: e }: { explanation: Explanation }) {
  const r = e.recommendation;
  const none = r.action === "no_recommendation";
  return (
    <section className="explanation" aria-label="Recommendation explanation">
      <h3>Why this quantity</h3>
      {e.policy && (
        <p>
          <Badge tone={e.policy.experimental ? "warning" : "ok"}>{e.policy.experimental ? "Experimental policy" : "Active policy"}</Badge>{" "}
          {e.policy.name}. {e.policy.note}
        </p>
      )}
      <p><strong>{none ? "No quantity advised (this is not the same as advising zero)." : r.advised_quantity === 0 ? "No order advised." : `Advised: ${r.advised_quantity} ${r.unit}.`}</strong> {r.why}</p>
      {e.missing_information.length > 0 && (
        <div className="banner banner-warning" role="note" aria-label="Missing information">
          <strong>Missing or weak information</strong>
          <ul>{e.missing_information.map((m) => <li key={m.input}><strong>{m.input}:</strong> {m.detail}. {m.effect}.</li>)}</ul>
        </div>
      )}
      <Facts title="Observed facts" rows={e.observed_facts} />
      <Facts title="Derived calculations" rows={e.derived_calculations} />
      {r.quantity_steps.length > 0 && (
        <section aria-label="Quantity steps">
          <h4>Quantity steps</h4>
          <ol>{r.quantity_steps.map((s) => <li key={s.step}>{label(s.step)}: <span className="num">{show(s.value)}</span>{s.rule ? ` (${s.rule})` : ""}{s.applied === true ? " - applied" : s.applied === false ? " - not applied" : ""}</li>)}</ol>
        </section>
      )}
      {e.assumptions.length > 0 && <section aria-label="Assumptions"><h4>Assumptions</h4><ul>{e.assumptions.map((a) => <li key={a}>{a}</li>)}</ul></section>}
      {e.uncertainty.note && <section aria-label="Uncertainty"><h4>Uncertainty</h4><p>{e.uncertainty.note}</p></section>}
      <section aria-label="Limitations"><h4>Limitations</h4><ul>{e.limitations.map((l) => <li key={l}>{l}</li>)}</ul></section>
      {r.requires_human_review && <p className="muted">A person must review this recommendation. The system never places an order.</p>}
    </section>
  );
}

export function explanationOf(rationale: Record<string, unknown> | null): Explanation | null {
  const x = rationale?.explanation as Explanation | undefined;
  return x && typeof x === "object" && Array.isArray(x.observed_facts) && x.recommendation ? x : null;
}
