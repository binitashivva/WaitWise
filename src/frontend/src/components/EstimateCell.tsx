import type { PredictionRow } from "../api/types";
import { clockTime } from "../lib/format";

interface EstimateCellProps {
  row: PredictionRow | undefined;
  /** Only a waiting patient ever gets a range; anyone else is a plain dash. */
  isWaiting: boolean;
  isLoading: boolean;
  isFetching: boolean;
  outOfDate: boolean;
  computedAt: string | null;
}

/** Shows a range, never a guaranteed time, and labels rule-based fallbacks as such. A waiting
 * patient never gets a bare dash: it always says why there is no range to show yet. */
export function EstimateCell({
  row,
  isWaiting,
  isLoading,
  isFetching,
  outOfDate,
  computedAt,
}: EstimateCellProps) {
  if (!isWaiting) return <span className="estimate estimate-unavailable">—</span>;

  if (isLoading) return <span className="estimate estimate-pending">Loading</span>;

  const hasRange = Boolean(row && row.method !== "unavailable" && row.start_from != null &&
    row.start_to != null);

  // A background refresh never hides a range that is already on screen -- it keeps showing the
  // last valid one, with a small note, instead of blanking the cell every 15 seconds.
  if (isFetching && !hasRange) return <span className="estimate estimate-pending">Updating</span>;

  if (outOfDate) {
    const when = clockTime(computedAt);
    return (
      <span className="estimate estimate-stale">
        Out of date{when ? `, last updated ${when}` : ""}
      </span>
    );
  }

  if (!row || !hasRange) {
    return <span className="estimate estimate-unavailable">No estimate available</span>;
  }

  const range = `${clockTime(row.start_from)}–${clockTime(row.start_to)}`;
  return (
    <span className="estimate">
      {range}
      {row.method === "rule_based" && <span className="tag tag-rule">rule-based</span>}
      {isFetching && <span className="estimate-updating-note">Updating</span>}
    </span>
  );
}
