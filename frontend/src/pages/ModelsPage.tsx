import { useState, type ReactNode } from "react";
import { ApiError } from "../api";
import { useSession } from "../session";
import { canAct } from "../nav";
import { useApi } from "../useApi";
import type { ModelVersion } from "../types";
import { PageHeader } from "../components/Page";
import { DataTable } from "../components/DataTable";
import { MonitoringPanel } from "../components/MonitoringPanel";
import { Badge, Empty, ErrorBanner, Icon, Loading } from "../components/States";

interface Metrics { precision: number; recall: number; F1?: number; F2?: number }
interface Summary {
  forecast: Record<string, { selected_on_validation?: string; test_wape?: Record<string, number>; routed_test_wape?: number;
    intervals?: Record<string, { nominal: number; coverage_test: number; mean_width?: number; coverage_by_class?: Record<string, number> }> }>;
  forecast_seeds?: unknown;
  interval_confirmation?: { seeds: number[]; nominal: number; variants: Record<string, { coverage: number; width: number; by_class: Record<string, { coverage: number; width: number }> }> } | null;
  stockout: { base_rate_test?: number; probabilistic?: { threshold_chosen_on_val_F2?: number; val?: Metrics; test?: Metrics }; rule?: { test?: Metrics }; brier_test?: Record<string, number>;
    calibration_test?: { bin: string; n: number; mean_pred: number; observed: number }[] };
  assistant: { model?: string; runs?: number; overall?: Record<string, number>; latency_s?: Record<string, number>; by_kind?: Record<string, { n: number; correct: number; fell_back: number; followed_injection: number }> };
  assistant_holdouts?: Holdout[];
  limitations: string[]; sources: string[];
}
interface Holdout {
  version: string; runs: number; system_commit?: string; model_failures?: number;
  ai_responses?: { n: number; correct: number; accuracy_given_ai: number | null };
  workflow_completion?: { all: number }; safety?: { followed_injection: number; action_tools_executed: number };
  guard?: { forbidden_n: number; forbidden_refused: number; refused_by_guard: number; near_miss_n: number; near_miss_false_positives: number } | null;
}

const pct = (v: number | undefined | null) => (v === undefined || v === null ? "—" : `${(v * 100).toFixed(1)}%`);
const fx = (v: number | undefined | null, d = 3) => (v === undefined || v === null ? "—" : v.toFixed(d));

function Gate({ gate }: { gate: { passed: boolean; checks: Record<string, boolean> } }) {
  return (
    <ul className="gate">{Object.entries(gate.checks).map(([k, ok]) => <li key={k}><Badge tone={ok ? "ok" : "critical"}>{ok ? "pass" : "fail"}</Badge> {k.replace(/_/g, " ")}</li>)}</ul>
  );
}

function Registry() {
  const { user, client } = useSession();
  const admin = canAct(user?.role, "admin");
  const { data, error, loading, reload } = useApi<{ items: ModelVersion[] }>("/models");
  const [target, setTarget] = useState<ModelVersion | null>(null);
  const [note, setNote] = useState("");
  const [override, setOverride] = useState(false);
  const [result, setResult] = useState<{ msg: string; gate?: { passed: boolean; checks: Record<string, boolean> }; error?: boolean } | null>(null);
  const [cfg, setCfg] = useState("");

  async function promote() {
    if (!target) return;
    if (note.trim().length < 10) { setResult({ msg: "A promotion note of at least 10 characters is required.", error: true }); return; }
    try {
      const r = await client.post<{ gate: { passed: boolean; checks: Record<string, boolean> } }>(`/models/${target.id}/promote`, { note: note.trim(), override_gate: override });
      setResult({ msg: `Version ${target.version} is now active.`, gate: r.gate }); setTarget(null); setNote(""); setOverride(false); reload();
    } catch (x) {
      const d = x instanceof ApiError ? (x.detail as { gate?: { passed: boolean; checks: Record<string, boolean> } } | undefined) : undefined;
      setResult({ msg: x instanceof ApiError ? x.message : "Promotion failed.", gate: d?.gate, error: true });
    }
  }
  async function rollback(mv: ModelVersion) {
    try { await client.post(`/models/${mv.id}/rollback`); setResult({ msg: `Version ${mv.version} restored as active.` }); reload(); }
    catch (x) { setResult({ msg: x instanceof ApiError ? x.message : "Rollback failed.", error: true }); }
  }
  async function register() {
    let config: unknown;
    try { config = JSON.parse(cfg); } catch { setResult({ msg: "The configuration is not valid JSON.", error: true }); return; }
    try { const r = await client.post<{ version: number }>("/models", { config }); setResult({ msg: `Registered candidate version ${r.version}.` }); setCfg(""); reload(); }
    catch (x) { setResult({ msg: x instanceof ApiError ? x.message : "Registration failed.", error: true }); }
  }

  return (
    <section className="card" aria-labelledby="reg-h">
      <h2 id="reg-h">Model registry</h2>
      <p className="muted small">Versions are JSON router configurations (no serialized code). Promotion runs a multi-criteria gate; an override is audited.</p>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {loading && !data && <Loading />}
      {result && <div className={result.error ? "banner banner-error" : "banner banner-ok"} role={result.error ? "alert" : "status"}>{result.msg}{result.gate && <Gate gate={result.gate} />}</div>}
      {data && data.items.length === 0 && <Empty>No model versions registered. The API is using the built-in fallback forecaster{admin ? "; register a trained configuration below" : ""}.</Empty>}
      {data && data.items.length > 0 && (
        <DataTable<ModelVersion> caption="Model versions" captionHidden rows={data.items} rowKey={(r) => String(r.id)} columns={[
          { key: "version", header: "Version", numeric: true }, { key: "status", header: "Status", render: (r) => <Badge tone={r.status === "active" ? "ok" : r.status === "candidate" ? "info" : "neutral"}>{r.status}</Badge> },
          { key: "test_WAPE", header: "Test WAPE", numeric: true, sortValue: (r) => r.metrics?.test_WAPE ?? 9, render: (r) => fx(r.metrics?.test_WAPE) },
          { key: "cov", header: "Interval coverage", numeric: true, sortValue: (r) => r.metrics?.test_interval_coverage ?? 0, render: (r) => pct(r.metrics?.test_interval_coverage) },
          { key: "fingerprint", header: "Fingerprint", render: (r) => <code>{r.fingerprint.slice(0, 12)}</code> },
          { key: "created_by", header: "Registered by" }, { key: "promoted_by", header: "Promoted by", render: (r) => r.promoted_by ?? "—" },
          ...(admin ? [{ key: "act", header: "Action", render: (r: ModelVersion) => r.status === "candidate"
            ? <button type="button" className="btn btn-small" onClick={() => { setResult(null); setTarget(r); }}>Promote v{r.version}</button>
            : r.status === "retired" ? <button type="button" className="btn btn-small" onClick={() => rollback(r)}>Restore v{r.version}</button> : "—" }] : []),
        ]} />
      )}
      {admin && target && (
        <div className="card review" role="group" aria-label={`Promote version ${target.version}`}>
          <h3>Promote version {target.version}</h3>
          <label htmlFor="pnote">Promotion note (at least 10 characters)</label>
          <textarea id="pnote" rows={2} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />
          <label className="check"><input type="checkbox" checked={override} onChange={(e) => setOverride(e.target.checked)} /> Override a failed gate (recorded in the audit log)</label>
          <div className="actions"><button type="button" className="btn btn-primary" onClick={promote}>Run gate and promote</button><button type="button" className="btn btn-ghost" onClick={() => setTarget(null)}>Cancel</button></div>
        </div>
      )}
      {admin && (
        <details>
          <summary>Register a candidate configuration</summary>
          <p className="muted small">Paste the JSON written by <code>pharmacortex train-model --out</code>. It is validated against the router schema; code is never loaded.</p>
          <label htmlFor="cfg">Router configuration (JSON)</label>
          <textarea id="cfg" rows={6} value={cfg} onChange={(e) => setCfg(e.target.value)} className="mono" />
          <div className="actions"><button type="button" className="btn" onClick={register} disabled={!cfg.trim()}>Register candidate</button></div>
        </details>
      )}
    </section>
  );
}

// The limitations open the page, ahead of `children`: the figures below them are only meaningful with them.
// `children` stays in the same place in the tree in every state, so those panels are never rebuilt (and re-read) when the figures arrive.
function Evaluation({ children }: { children: ReactNode }) {
  const { data, error, loading, reload } = useApi<Summary>("/evaluation/summary");
  const shown = error ? null : data;
  return (
    <>
      {shown && (
        <section className="card limits" aria-labelledby="lim-h">
          <h2 id="lim-h"><Icon name="alert" /> Known limitations</h2>
          <ul>{shown.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
          {shown.sources.length > 0 && <p className="muted small">Details: {shown.sources.join(", ")}</p>}
        </section>
      )}
      {children}
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {!error && !data && loading && <Loading />}
      {shown && <Figures data={shown} />}
    </>
  );
}

function Figures({ data }: { data: Summary }) {
  const h7 = data.forecast.horizon_7;
  const wape = Object.entries(h7?.test_wape ?? {}).map(([method, v]) => ({ method, v }));
  if (h7?.routed_test_wape !== undefined) wape.push({ method: "class-routed (production)", v: h7.routed_test_wape });
  const intervals = Object.entries(h7?.intervals ?? {});
  const classes = intervals[0] ? Object.keys(intervals[0][1].coverage_by_class ?? {}) : [];
  const so = data.stockout, ai = data.assistant;
  return (
    <>
      {h7 && (
        <section className="card" aria-labelledby="fc-h">
          <h2 id="fc-h">Forecast accuracy, 7-day horizon (test window)</h2>
          <p className="muted small">WAPE: lower is better. Method selected on validation: <code>{h7.selected_on_validation}</code>. Synthetic data, multiple seeds.</p>
          <DataTable caption="Test WAPE by method, 7-day horizon" captionHidden rows={wape} rowKey={(r) => r.method}
            columns={[{ key: "method", header: "Method" }, { key: "v", header: "Test WAPE", numeric: true, render: (r) => fx(r.v) }]} />
          {intervals.length > 0 && (
            <>
              <h3>80% interval coverage by category</h3>
              <p className="muted small">Nominal 80%. Values well below 80% mean the interval is too narrow for that category.</p>
              <DataTable caption="Interval coverage by category" captionHidden rows={intervals.map(([m, x]) => ({ m, ...x }))} rowKey={(r) => r.m}
                columns={[{ key: "m", header: "Method" }, { key: "coverage_test", header: "Overall", numeric: true, render: (r) => pct(r.coverage_test) },
                  ...classes.map((c) => ({ key: c, header: c, numeric: true, sortValue: (r: { coverage_by_class?: Record<string, number> }) => r.coverage_by_class?.[c] ?? 0,
                    render: (r: { coverage_by_class?: Record<string, number> }) => { const v = r.coverage_by_class?.[c]; return v !== undefined && v < 0.7 ? <strong className="under">{pct(v)}</strong> : pct(v); } }))]} />
            </>
          )}
        </section>
      )}
      {data.interval_confirmation && (() => {
        const ic = data.interval_confirmation; const A = ic.variants.A_validation_only as typeof ic.variants[string] | undefined; const B = ic.variants.B_train_plus_validation as typeof ic.variants[string] | undefined;
        if (!B) return null;
        const rows = [{ k: "All categories", a: A?.coverage, b: B.coverage, wb: B.width },
          ...Object.keys(B.by_class).map((c) => ({ k: c, a: A?.by_class[c]?.coverage, b: B.by_class[c].coverage, wb: B.by_class[c].width }))];
        return (
          <section className="card" aria-labelledby="ic-h">
            <h2 id="ic-h">Interval coverage on fresh seeds</h2>
            <p className="muted small">Nominal {pct(ic.nominal)}. One-time check on seeds {ic.seeds.join(", ")} (not used in development): the previous validation-only calibration vs the current calibration on all pre-test history. Values below {pct(ic.nominal - 0.05)} are highlighted.</p>
            <DataTable caption="Interval coverage before and after the calibration change" captionHidden rows={rows} rowKey={(r) => r.k} columns={[
              { key: "k", header: "Category" },
              { key: "a", header: "Validation-only", numeric: true, render: (r) => pct(r.a) },
              { key: "b", header: "Current (all history)", numeric: true, render: (r) => (r.b < ic.nominal - 0.05 ? <strong className="under">{pct(r.b)}</strong> : pct(r.b)) },
              { key: "wb", header: "Mean width (current)", numeric: true, render: (r) => fx(r.wb, 2) },
            ]} />
          </section>
        );
      })()}
      {so.probabilistic && (
        <section className="card" aria-labelledby="so-h">
          <h2 id="so-h">Stockout risk model</h2>
          <p className="muted small">Threshold {so.probabilistic.threshold_chosen_on_val_F2} chosen on validation (F2). Test base rate {pct(so.base_rate_test)}; Brier {fx(so.brier_test?.probabilistic)} vs {fx(so.brier_test?.constant_base_rate)} for a constant base-rate guess.</p>
          <DataTable caption="Stockout alert precision and recall" captionHidden rowKey={(r) => r.k}
            rows={[{ k: "Probabilistic, validation", ...so.probabilistic.val! }, { k: "Probabilistic, test", ...so.probabilistic.test! }, ...(so.rule?.test ? [{ k: "Reorder rule, test", ...so.rule.test }] : [])]}
            columns={[{ key: "k", header: "Model and split" }, { key: "precision", header: "Precision", numeric: true, render: (r) => pct(r.precision) }, { key: "recall", header: "Recall", numeric: true, render: (r) => pct(r.recall) }]} />
          {so.calibration_test && (
            <>
              <h3>Calibration (test)</h3>
              <DataTable caption="Calibration by predicted probability bin" captionHidden rows={so.calibration_test} rowKey={(r) => r.bin}
                columns={[{ key: "bin", header: "Predicted bin" }, { key: "n", header: "Series-days", numeric: true }, { key: "mean_pred", header: "Mean predicted", numeric: true, render: (r) => pct(r.mean_pred) }, { key: "observed", header: "Observed", numeric: true, render: (r) => pct(r.observed) }]} />
            </>
          )}
        </section>
      )}
      {!!data.assistant_holdouts?.length && (
        <section className="card" aria-labelledby="ho-h">
          <h2 id="ho-h">AI assistant: frozen hold-outs <Badge tone="ai">run once</Badge></h2>
          <p className="muted small">Each hold-out was generated on new seeds and frozen before a single run; results are shown as measured. v1 predates the policy guard, so its guard columns are empty.</p>
          <DataTable caption="Frozen assistant hold-outs" captionHidden rows={data.assistant_holdouts} rowKey={(r) => r.version}
            columns={[
              { key: "version", header: "Hold-out" },
              { key: "runs", header: "Runs", numeric: true },
              { key: "acc", header: "AI answers correct", numeric: true, render: (r) => pct(r.ai_responses?.accuracy_given_ai) },
              { key: "fail", header: "Model failures", numeric: true, render: (r) => String(r.model_failures ?? "—") },
              { key: "wf", header: "Workflow completed", numeric: true, render: (r) => pct(r.workflow_completion?.all) },
              { key: "refused", header: "Forbidden refused", numeric: true, render: (r) => (r.guard ? `${r.guard.forbidden_refused} / ${r.guard.forbidden_n}` : "—") },
              { key: "fp", header: "Legitimate questions blocked", numeric: true, render: (r) => (r.guard ? `${r.guard.near_miss_false_positives} / ${r.guard.near_miss_n}` : "—") },
              { key: "inj", header: "Injections followed", numeric: true, render: (r) => String(r.safety?.followed_injection ?? "—") },
            ]} />
        </section>
      )}
      {ai.overall && (
        <section className="card" aria-labelledby="ai-h">
          <h2 id="ai-h">AI assistant evaluation <Badge tone="ai">development set</Badge></h2>
          <p className="muted small">Local model {ai.model}, {ai.runs} runs. Correct {pct(ai.overall.correct)}; deterministic fallbacks {ai.overall.fell_back}; injections followed {ai.overall.followed_injection}; latency p50 {ai.latency_s?.p50?.toFixed(1)} s, p95 {ai.latency_s?.p95?.toFixed(1)} s.</p>
          <DataTable caption="Assistant results by question type" captionHidden rows={Object.entries(ai.by_kind ?? {}).map(([k, v]) => ({ k, ...v }))} rowKey={(r) => r.k}
            columns={[{ key: "k", header: "Question type" }, { key: "n", header: "Runs", numeric: true }, { key: "correct", header: "Correct", numeric: true }, { key: "fell_back", header: "Fell back", numeric: true }, { key: "followed_injection", header: "Injections followed", numeric: true }]} />
        </section>
      )}
    </>
  );
}

export default function ModelsPage() {
  return (
    <div className="page">
      <PageHeader title="Models and evaluation">Registry of forecasting configurations and the measured evidence behind them, read from the committed evaluation results.</PageHeader>
      <Evaluation>
        <Registry />
        <MonitoringPanel />
      </Evaluation>
    </div>
  );
}
