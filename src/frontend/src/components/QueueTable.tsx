import type { PredictionRow, QueueVisit } from "../api/types";
import { clockTime } from "../lib/format";
import { EstimateCell } from "./EstimateCell";

interface QueueTableProps {
  visits: QueueVisit[];
  predictionsByVisit: Map<string, PredictionRow>;
  predictionsLoading: boolean;
  predictionsFetching: boolean;
  outOfDate: boolean;
  computedAt: string | null;
  currentVisitId: string | null;
  /** A future day has no queue order or estimates yet. */
  bookingsOnly?: boolean;
  renderActions?: (visit: QueueVisit) => React.ReactNode;
}

const STATUS_LABEL: Record<QueueVisit["status"], string> = {
  booked: "Booked",
  waiting: "Waiting",
  in_consultation: "In consultation",
  seen: "Seen",
  cancelled: "Cancelled",
  no_show: "No-show",
};

export function QueueTable({
  visits,
  predictionsByVisit,
  predictionsLoading,
  predictionsFetching,
  outOfDate,
  computedAt,
  currentVisitId,
  bookingsOnly = false,
  renderActions,
}: QueueTableProps) {
  if (visits.length === 0) {
    return <p className="empty-state">No patients yet.</p>;
  }

  return (
    <table className="queue-table">
      <thead>
        <tr>
          <th>Token</th>
          <th>Type</th>
          <th>Booked</th>
          <th>Status</th>
          {!bookingsOnly && <th>Ahead</th>}
          {!bookingsOnly && <th>Estimated start</th>}
          {renderActions && <th>Actions</th>}
        </tr>
      </thead>
      <tbody>
        {visits.map((visit) => (
          <tr
            key={visit.visit_id}
            data-testid={`queue-row-${visit.token_number}`}
            className={visit.visit_id === currentVisitId ? "row-current" : undefined}
          >
            <td>{visit.token_number ?? "—"}</td>
            <td>
              {visit.appointment_type}
              {" · "}
              {visit.patient_type ?? "type not known"}
            </td>
            <td>{visit.booked_time ? clockTime(visit.booked_time) : "—"}</td>
            <td>
              {STATUS_LABEL[visit.status]}
              {visit.no_show_flagged && <span className="tag tag-no-show">no-show flagged</span>}
            </td>
            {!bookingsOnly && (
              <>
                <td>{visit.patients_ahead ?? "—"}</td>
                <td data-testid="estimate">
                  <EstimateCell
                    row={predictionsByVisit.get(visit.visit_id)}
                    isWaiting={visit.status === "waiting"}
                    isLoading={predictionsLoading}
                    isFetching={predictionsFetching}
                    outOfDate={outOfDate}
                    computedAt={computedAt}
                  />
                </td>
              </>
            )}
            {renderActions && <td className="actions-cell">{renderActions(visit)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
