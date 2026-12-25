import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { MonitoringPanel } from "./MonitoringPanel";

const score = { n: 12, wape: 0.1, bias: 0.02, interval_coverage: 0.95, interval_width: 7.5, interval_score: 8.25, median_scaled_error: null, scaled_undefined: 1, excluded: 0, unforecastable: 0 };
const report = {
  as_of: "2026-01-31", model: { model_version_id: null, fingerprint: "x" }, reference_method: "ma28", window_days: 28, note: null, limitations: ["Report only."],
  windows: [{ first_target_day: "2026-01-04", last_target_day: "2026-01-31", data: { completeness: 1, missing_series_days: 0, input_completeness: 1 }, active: score, reference: score }],
  demand_level: { series_compared: 1, ratio_quartiles: [0.9, 1, 1.1], meaning: "m" },
  by_class: { respiratory: { active: score, reference: score } },
  by_pattern: { lumpy: { series: 18, medications: 6, active: { ...score, mae: 0.32, excluded: 7 }, reference: score } },
  series: { scored: 1, scale_undefined: 2, no_scored_forecast: 0, scaled_mae_quartiles: [0.5, 0.75, 1], above_reference: 0, meaning: "error over last-week error",
    largest_scaled_error: [{ location_id: "LOC-A", med_id: "MED-001", n: 12, scaled_mae: 1.4, reference_scaled_mae: 1.2 }] },
};

vi.mock("../useApi", () => ({ useApi: () => ({ data: report, error: null, loading: false, reload: () => {} }) }));

describe("forecast monitoring panel", () => {
  it("shows group and series results, says what could not be computed, and never shows an undefined figure as zero", () => {
    render(<MonitoringPanel />);
    const groups = screen.getByRole("group", { name: "Forecast error and interval results by medication group" });
    expect(within(groups).getByText("respiratory")).toBeInTheDocument();
    const patterns = screen.getByRole("group", { name: "Forecast error and interval results by demand pattern" });
    for (const text of ["lumpy", "18", "6", "0.32", "7"]) expect(within(patterns).getByText(text)).toBeInTheDocument();
    const series = screen.getByRole("group", { name: "Series with the largest scaled forecast error" });
    expect(within(series).getByText("MED-001")).toBeInTheDocument();
    expect(screen.getByText(/Scale not computable for 2 series/)).toBeInTheDocument();
    const windows = screen.getByRole("group", { name: "Forecast error and data completeness by window" });
    expect(within(windows).getByText("—")).toBeInTheDocument();
  });
});
