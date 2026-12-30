import { useMemo } from "react";
import * as api from "../api/endpoints";
import { usePolledQuery } from "./usePolledQuery";
import type { PredictionRow } from "../api/types";

export interface PredictionsState {
  byVisit: Map<string, PredictionRow>;
  /** No data has ever arrived for this doctor/day yet. */
  isLoading: boolean;
  /** A fetch is in flight right now (initial or a refresh); there may already be older data. */
  isFetching: boolean;
  /** The server's own staleness flag, or ours once the connection has been lost. */
  outOfDate: boolean;
  computedAt: string | null;
  refetchNow: () => void;
}

/** Every screen that shows a queue -- Reception included -- shows the same estimates, fetched
 * the same way, so two screens never disagree about the same patient at the same moment. */
export function usePredictions(
  doctorId: string,
  day: string,
  enabled: boolean,
  connectionLost: boolean,
): PredictionsState {
  const query = usePolledQuery(
    ["predictions", doctorId, day],
    (auto) => api.predictions(doctorId, day, auto),
    { enabled },
  );

  const byVisit = useMemo(() => {
    const map = new Map<string, PredictionRow>();
    for (const row of query.data?.rows ?? []) map.set(row.visit_id, row);
    return map;
  }, [query.data]);

  return {
    byVisit,
    isLoading: query.isLoading,
    isFetching: query.isFetching,
    outOfDate: (query.data?.out_of_date ?? false) || connectionLost,
    computedAt: query.data?.computed_at ?? null,
    refetchNow: query.refetchNow,
  };
}
