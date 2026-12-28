import { BarCell } from "./BarCell";
import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AssistantAnswer, friendlyReason } from "./AssistantAnswer";
import { DataTable } from "./DataTable";
import { ForecastChart } from "./ForecastChart";

describe("AssistantAnswer", () => {
  it("labels a verified AI explanation and lists its cited sources", () => {
    render(<AssistantAnswer result={{ ai_generated: true, verified: true, status: "answered", answer: "On hand is 41 units.", claims: [{ text: "on hand", value: 41, source_id: "riskprob:LOC-A:MED-001:2026-12-31" }], fallback_reason: null, as_of: "2026-12-31" }} />);
    const panel = screen.getByRole("region", { name: /ai explanation/i });
    expect(within(panel).getByText(/verified against deterministic results/i)).toBeInTheDocument();
    expect(within(panel).getByText("riskprob:LOC-A:MED-001:2026-12-31")).toBeInTheDocument();
    expect(screen.queryByText(/deterministic summary/i)).not.toBeInTheDocument();
  });

  it("shows a plain reason for model failures and keeps the raw error behind a disclosure", () => {
    render(<AssistantAnswer result={{ ai_generated: false, verified: false, answer: "x", claims: [], sources: [], fallback_reason: "model unavailable or failed: JSONDecodeError: Expecting value", as_of: "2026-12-31" }} />);
    expect(screen.getByText(/local model did not return a usable answer/i)).toBeVisible();
    expect(screen.getByText(/JSONDecodeError/)).not.toBeVisible();
  });

  it("labels a policy-guard refusal as such, not as a data summary", () => {
    render(<AssistantAnswer result={{ ai_generated: false, verified: false, status: "cannot_answer", guard: "clinical", answer: "I cannot help with this.", claims: [], sources: [], fallback_reason: "request outside the assistant's scope (policy guard)", as_of: "2026-12-31" }} />);
    expect(screen.getByRole("region", { name: /policy refusal/i })).toHaveTextContent("I cannot help with this.");
    expect(screen.queryByRole("region", { name: /deterministic summary/i })).not.toBeInTheDocument();
  });

  it("labels a deterministic fallback and states why AI was not used", () => {
    render(<AssistantAnswer result={{ ai_generated: false, verified: false, answer: "LOC-A MED-005: 27% chance", claims: [], sources: ["riskprob:LOC-A:MED-005:2026-12-31"], fallback_reason: "answer failed verification", as_of: "2026-12-31" }} />);
    const panel = screen.getByRole("region", { name: /deterministic summary/i });
    expect(within(panel).getByText(/answer failed verification/i)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: /ai explanation/i })).not.toBeInTheDocument();
  });
});

describe("DataTable", () => {
  const rows = [{ id: "b", qty: 2 }, { id: "a", qty: 10 }];
  const cols = [{ key: "id", header: "Item" }, { key: "qty", header: "Quantity", numeric: true }] as const;

  it("sorts by a column and exposes aria-sort", async () => {
    render(<DataTable caption="Stock" rows={rows} columns={[...cols]} rowKey={(r) => r.id} />);
    const qtyHeader = screen.getByRole("columnheader", { name: /quantity/i });
    await userEvent.click(within(qtyHeader).getByRole("button"));
    expect(qtyHeader).toHaveAttribute("aria-sort", "ascending");
    const cells = screen.getAllByRole("row").slice(1).map((r) => within(r).getAllByRole("cell")[1].textContent);
    expect(cells).toEqual(["2", "10"]);
    await userEvent.click(within(qtyHeader).getByRole("button"));
    expect(qtyHeader).toHaveAttribute("aria-sort", "descending");
  });

  it("can turn any table into labelled rows: one element per cell, and a class saying how many columns there are", () => {
    const many = Array.from({ length: 11 }, (_, i) => ({ key: `c${i}`, header: `Column ${i}`, render: () => <>part one<span> part two</span></> }));
    const { unmount } = render(<DataTable caption="Stock" rows={rows} columns={many} rowKey={(r) => r.id} />);
    expect(screen.getByRole("table")).toHaveClass("table-stack", "cols-wide");
    for (const cell of screen.getAllByRole("cell")) expect(cell.children).toHaveLength(1);      // a second element would land under the label
    unmount();
    render(<DataTable caption="Stock" rows={rows} columns={[...cols]} rowKey={(r) => r.id} />);
    const table = screen.getByRole("table");
    expect(table).toHaveClass("table-stack");
    expect(table).not.toHaveClass("cols-wide");
    expect(table).not.toHaveClass("cols-mid");
    expect(table).toHaveClass("cols-few");   // up to five columns stack only when the table is really narrow
  });

  it("shows an explicit empty state", () => {
    render(<DataTable caption="Stock" rows={[]} columns={[...cols]} rowKey={(r: { id: string }) => r.id} empty="No items match." />);
    expect(screen.getByText("No items match.")).toBeInTheDocument();
  });
});

describe("ForecastChart", () => {
  it("describes the chart in text and offers a data table", async () => {
    const history = Array.from({ length: 30 }, (_, i) => ({ date: `2026-12-${String(i + 1).padStart(2, "0")}`, units: i % 7 }));
    render(<ForecastChart history={history} forecast={4.2} interval={[2.1, 6.3]} horizonDays={7} unit="units per day" />);
    expect(screen.getByRole("img", { name: /forecast 4\.2 units per day/i })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /show data table/i }));
    expect(screen.getByRole("table")).toBeInTheDocument();
  });
});

describe("friendlyReason", () => {
  it("says the language model is switched off when it was not opted in", () => {
    expect(friendlyReason("language model disabled")).toMatch(/switched off \(it is experimental and optional\)/);
  });
});

describe("a simulated probability", () => {
  it("is never printed as a certain 0% or 100%", () => {
    render(<><BarCell value={0} /><BarCell value={1} /></>);
    expect(screen.getByText("<1%")).toBeInTheDocument();
    expect(screen.getByText(">99%")).toBeInTheDocument();
  });
});
