import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { EstimateCell } from "./EstimateCell";
import type { PredictionRow } from "../api/types";

const READY_ROW: PredictionRow = {
  visit_id: "V-1",
  method: "model",
  reason: null,
  point_minutes: 20,
  display_lower: 15,
  display_upper: 25,
  patients_ahead: 1,
  reference_time: "2026-12-28T09:45:00",
  start_from: "2026-12-28T09:45:00",
  start_to: "2026-12-28T10:05:00",
};

const BASE = {
  row: undefined as PredictionRow | undefined,
  isWaiting: true,
  isLoading: false,
  isFetching: false,
  outOfDate: false,
  computedAt: null as string | null,
};

describe("EstimateCell", () => {
  it("never shows a bare dash for a waiting patient with no row yet -- it says why", () => {
    render(<EstimateCell {...BASE} />);
    expect(screen.queryByText("—")).not.toBeInTheDocument();
  });

  it("shows 'Loading' while the predictions query has never returned data", () => {
    render(<EstimateCell {...BASE} isLoading />);
    expect(screen.getByText("Loading")).toBeInTheDocument();
  });

  it("keeps showing the last valid range during a background refresh, with a small " +
     "'Updating' note, instead of hiding it", () => {
    render(<EstimateCell {...BASE} row={READY_ROW} isFetching />);
    expect(screen.getByText(/09:45.*10:05/)).toBeInTheDocument();
    expect(screen.getByText("Updating")).toBeInTheDocument();
  });

  it("falls back to plain 'Updating' when a refresh is in flight and there is no prior range",
    () => {
      render(<EstimateCell {...BASE} isFetching />);
      expect(screen.getByText("Updating")).toBeInTheDocument();
    });

  it("shows 'Out of date, last updated HH:MM' when stale, using the last computed time", () => {
    render(<EstimateCell {...BASE} row={READY_ROW} outOfDate computedAt="2026-12-28T09:40:00" />);
    expect(screen.getByText("Out of date, last updated 09:40")).toBeInTheDocument();
  });

  it("shows 'No estimate available' when the method is unavailable", () => {
    render(<EstimateCell {...BASE} row={{ ...READY_ROW, method: "unavailable" }} />);
    expect(screen.getByText("No estimate available")).toBeInTheDocument();
  });

  it("shows 'No estimate available' when no row exists for a waiting patient", () => {
    render(<EstimateCell {...BASE} row={undefined} />);
    expect(screen.getByText("No estimate available")).toBeInTheDocument();
  });

  it("shows the range, with a rule-based tag, once data is ready and in date", () => {
    render(<EstimateCell {...BASE} row={{ ...READY_ROW, method: "rule_based" }} />);
    expect(screen.getByText(/09:45.*10:05/)).toBeInTheDocument();
    expect(screen.getByText("rule-based")).toBeInTheDocument();
  });

  it("keeps a plain dash for a patient who is not waiting, even with no row", () => {
    render(<EstimateCell {...BASE} isWaiting={false} />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });
});
