import { useEffect, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api/endpoints";
import { usePolledQuery } from "../hooks/usePolledQuery";
import { usePredictions } from "../hooks/usePredictions";
import { useAction } from "../hooks/useAction";
import { useConnectionLost } from "../hooks/useNetworkStatus";
import { Banner } from "../components/Banner";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { QueueTable } from "../components/QueueTable";
import { TopBar } from "../components/TopBar";
import type { Doctor } from "../api/types";

type Pending =
  | { kind: "call-next"; visitId: string }
  | { kind: "finish"; visitId: string }
  | { kind: "start-emergency" }
  | { kind: "finish-emergency" }
  | { kind: "unavailable" }
  | { kind: "available" }
  | null;

/** Shared by Nurse and Doctor: both act on one doctor's live queue. */
export function CareScreen() {
  const { identity, today, setToday } = useAuth();
  const connectionLost = useConnectionLost();
  const doctorsQuery = usePolledQuery(["doctors"], api.doctors);
  const doctors: Doctor[] = doctorsQuery.data ?? [];
  const isDoctorRole = identity?.role === "Doctor";

  const [doctorId, setDoctorId] = useState<string>("");
  const activeDoctorId = isDoctorRole
    ? identity?.doctor_id ?? ""
    : doctorId || doctors[0]?.doctor_id || "";

  const queueQuery = usePolledQuery(
    ["queue", activeDoctorId, today ?? ""],
    (auto) => api.queue(activeDoctorId, today ?? "", auto),
    { enabled: Boolean(activeDoctorId && today) },
  );
  const queue = queueQuery.data;
  useEffect(() => {
    if (queue?.today) setToday(queue.today);
  }, [queue?.today, setToday]);

  const predictions = usePredictions(
    activeDoctorId,
    today ?? "",
    Boolean(activeDoctorId && today),
    connectionLost,
  );

  const [pending, setPending] = useState<Pending>(null);
  const [outOfOrderReason, setOutOfOrderReason] = useState("");

  const callNext = useAction((requestId: string, visitId: string) =>
    api.callNext(activeDoctorId, { visit_id: visitId }, requestId),
  );
  const callOutOfOrder = useAction((requestId: string, visitId: string, reason: string) =>
    api.callOutOfOrder(activeDoctorId, { visit_id: visitId, reason }, requestId),
  );
  const finish = useAction((requestId: string, visitId: string) =>
    api.finishConsultation(activeDoctorId, { visit_id: visitId }, requestId),
  );
  const reportEmergency = useAction((requestId: string) => api.reportEmergency(activeDoctorId, {}, requestId));
  const startEmergency = useAction((requestId: string) => api.startEmergency(activeDoctorId, {}, requestId));
  const finishEmergency = useAction((requestId: string) => api.finishEmergency(activeDoctorId, {}, requestId));
  const reportUnavailable = useAction((requestId: string) =>
    api.reportUnavailable(activeDoctorId, {}, requestId),
  );
  const reportAvailable = useAction((requestId: string) =>
    api.reportAvailable(activeDoctorId, {}, requestId),
  );

  const statuses = [
    callNext.state.status,
    callOutOfOrder.state.status,
    finish.state.status,
    reportEmergency.state.status,
    startEmergency.state.status,
    finishEmergency.state.status,
    reportUnavailable.state.status,
    reportAvailable.state.status,
  ];
  useEffect(() => {
    if (statuses.some((s) => s === "done")) {
      queueQuery.refetchNow();
      predictions.refetchNow();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, statuses);

  const doctorPresent = queue?.doctor_status !== "away" && queue?.doctor_active;
  const canStartEmergency = Boolean(doctorPresent && queue && queue.emergencies_pending > 0 && !queue.on_emergency);
  const canCall = Boolean(doctorPresent && queue && !queue.current_visit_id && !queue.on_emergency);
  const waitingVisits = (queue?.visits ?? []).filter((v) => v.status === "waiting");

  const currentVisit = queue?.visits.find((v) => v.visit_id === queue.current_visit_id);
  const doctorStatusLabel = currentVisit
    ? `Doctor: with token ${currentVisit.token_number}`
    : `Doctor: ${queue?.doctor_status ?? "—"}`;
  const nextVisit = queue?.visits.find((v) => v.visit_id === queue.next_visit_id);
  const nextLabel = queue?.next_visit_id
    ? `Next: token ${nextVisit?.token_number ?? queue.next_visit_id}`
    : "Next: not decided yet";

  return (
    <div className="screen">
      <TopBar title={isDoctorRole ? "Doctor" : "Nurse"} />
      {connectionLost && (
        <Banner kind="warning">Lost connection to the server. Showing the last data received.</Banner>
      )}

      <section className="panel">
        <h2>Doctor</h2>
        {isDoctorRole ? (
          <p>
            {activeDoctorId}
            {doctors[0] && ` (${doctors[0].specialization})`}
          </p>
        ) : (
          <select value={activeDoctorId} onChange={(e) => setDoctorId(e.target.value)}>
            {doctors.map((d) => (
              <option key={d.doctor_id} value={d.doctor_id}>
                {d.doctor_id} ({d.specialization}) {d.active ? "" : "— inactive"}
              </option>
            ))}
          </select>
        )}
      </section>

      {queue && (
        <section className="panel">
          <h2>
            {doctorStatusLabel}
            {queue.on_emergency && <span className="tag tag-emergency">on emergency</span>}
            {queue.emergencies_pending > 0 && (
              <span className="tag tag-emergency">{queue.emergencies_pending} emergency(ies) pending</span>
            )}
          </h2>
          <p className="next-indicator">{nextLabel}</p>
          <div className="row-actions">
            {queue.doctor_status !== "away" ? (
              <button type="button" onClick={() => setPending({ kind: "unavailable" })}>
                Mark unavailable
              </button>
            ) : (
              <button type="button" onClick={() => setPending({ kind: "available" })}>
                Mark available
              </button>
            )}
            <button type="button" onClick={() => reportEmergency.start()}>
              Report emergency
            </button>
            {canStartEmergency && (
              <button type="button" onClick={() => setPending({ kind: "start-emergency" })}>
                Start emergency
              </button>
            )}
            {queue.on_emergency && (
              <button type="button" onClick={() => setPending({ kind: "finish-emergency" })}>
                Finish emergency
              </button>
            )}
          </div>

          {canCall && waitingVisits.length > 0 && (
            <div className="row-actions">
              {queue.next_visit_id && (
                <button
                  type="button"
                  className="primary"
                  onClick={() => setPending({ kind: "call-next", visitId: queue.next_visit_id! })}
                >
                  Call next (token{" "}
                  {queue.visits.find((v) => v.visit_id === queue.next_visit_id)?.token_number})
                </button>
              )}
            </div>
          )}

          <h3>Queue</h3>
          <QueueTable
            visits={queue.visits}
            predictionsByVisit={predictions.byVisit}
            predictionsLoading={predictions.isLoading}
            predictionsFetching={predictions.isFetching}
            outOfDate={predictions.outOfDate}
            computedAt={predictions.computedAt}
            currentVisitId={queue.current_visit_id}
            renderActions={(visit) => (
              <div className="row-actions">
                {visit.status === "in_consultation" && (
                  <button
                    type="button"
                    className="primary"
                    onClick={() => setPending({ kind: "finish", visitId: visit.visit_id })}
                  >
                    Finish consultation
                  </button>
                )}
                {visit.status === "waiting" &&
                  visit.visit_id !== queue.next_visit_id &&
                  canCall && (
                    <button
                      type="button"
                      onClick={() => {
                        setOutOfOrderReason("");
                        setPending({ kind: "call-next", visitId: visit.visit_id });
                      }}
                    >
                      Call out of order
                    </button>
                  )}
              </div>
            )}
          />
        </section>
      )}

      {pending?.kind === "call-next" && queue?.next_visit_id === pending.visitId && (
        <ConfirmDialog
          title="Call this patient next?"
          message="This is the next patient in line."
          confirmLabel="Call"
          busy={callNext.isPending}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            callNext.start(pending.visitId);
            setPending(null);
          }}
        />
      )}

      {pending?.kind === "call-next" && queue?.next_visit_id !== pending.visitId && (
        <div className="dialog-overlay">
          <div className="dialog">
            <h2>Reason for calling out of order</h2>
            <textarea
              value={outOfOrderReason}
              onChange={(e) => setOutOfOrderReason(e.target.value)}
              placeholder="Required"
            />
            <div className="dialog-actions">
              <button type="button" onClick={() => setPending(null)}>
                Cancel
              </button>
              <button
                type="button"
                className="danger"
                disabled={!outOfOrderReason.trim() || callOutOfOrder.isPending}
                onClick={() => {
                  callOutOfOrder.start(pending.visitId, outOfOrderReason.trim());
                  setPending(null);
                }}
              >
                Call
              </button>
            </div>
          </div>
        </div>
      )}

      {pending?.kind === "finish" && (
        <ConfirmDialog
          title="Finish this consultation?"
          message="The patient's visit will be marked as seen."
          confirmLabel="Finish"
          busy={finish.isPending}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            finish.start(pending.visitId);
            setPending(null);
          }}
        />
      )}

      {pending?.kind === "start-emergency" && (
        <ConfirmDialog
          title="Start the emergency?"
          message="The current patient's consultation (if any) will pause while the emergency is handled."
          confirmLabel="Start emergency"
          busy={startEmergency.isPending}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            startEmergency.start();
            setPending(null);
          }}
        />
      )}

      {pending?.kind === "finish-emergency" && (
        <ConfirmDialog
          title="Finish the emergency?"
          message="The queue will resume as normal."
          confirmLabel="Finish emergency"
          busy={finishEmergency.isPending}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            finishEmergency.start();
            setPending(null);
          }}
        />
      )}

      {pending?.kind === "unavailable" && (
        <ConfirmDialog
          title="Mark this doctor unavailable?"
          message="No new walk-ins or bookings will be accepted until marked available again."
          confirmLabel="Mark unavailable"
          busy={reportUnavailable.isPending}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            reportUnavailable.start();
            setPending(null);
          }}
        />
      )}

      {pending?.kind === "available" && (
        <ConfirmDialog
          title="Mark this doctor available?"
          message="The queue will resume accepting new patients."
          confirmLabel="Mark available"
          busy={reportAvailable.isPending}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            reportAvailable.start();
            setPending(null);
          }}
        />
      )}

      {[callNext, callOutOfOrder, finish, reportEmergency, startEmergency, finishEmergency,
        reportUnavailable, reportAvailable].map((action, i) =>
        action.state.status === "failed" ? (
          <Banner key={i} kind="error">
            {action.state.error.message}
          </Banner>
        ) : action.state.status === "unknown" ? (
          <Banner key={i} kind="warning">
            Not confirmed yet — the connection dropped.{" "}
            <button type="button" onClick={action.tryAgain}>
              Try again
            </button>
          </Banner>
        ) : null,
      )}
    </div>
  );
}
