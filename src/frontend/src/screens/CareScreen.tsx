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
import { clockTime } from "../lib/format";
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

  const callNext = useAction((requestId: string, doctorId: string, visitId: string) =>
    api.callNext(doctorId, { visit_id: visitId }, requestId),
  );
  const callOutOfOrder = useAction(
    (requestId: string, doctorId: string, visitId: string, reason: string) =>
      api.callOutOfOrder(doctorId, { visit_id: visitId, reason }, requestId),
  );
  const finish = useAction((requestId: string, doctorId: string, visitId: string) =>
    api.finishConsultation(doctorId, { visit_id: visitId }, requestId),
  );
  const reportEmergency = useAction((requestId: string, doctorId: string) =>
    api.reportEmergency(doctorId, {}, requestId),
  );
  const startEmergency = useAction((requestId: string, doctorId: string) =>
    api.startEmergency(doctorId, {}, requestId),
  );
  const finishEmergency = useAction((requestId: string, doctorId: string) =>
    api.finishEmergency(doctorId, {}, requestId),
  );
  const reportUnavailable = useAction((requestId: string, doctorId: string) =>
    api.reportUnavailable(doctorId, {}, requestId),
  );
  const reportAvailable = useAction((requestId: string, doctorId: string) =>
    api.reportAvailable(doctorId, {}, requestId),
  );

  function tokenLabel(visitId: string): string {
    const visit = queue?.visits.find((v) => v.visit_id === visitId);
    return visit ? `token ${visit.token_number}` : visitId;
  }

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
    if (statuses.some((s) => s === "done" || s === "failed")) {
      queueQuery.refetchNow();
      predictions.refetchNow();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, statuses);

  // The server never reports "away": a doctor is present unless off shift or marked
  // unavailable (a break or an emergency do not make the doctor absent). An inactive doctor
  // only takes no new patients; those already in the queue are still handled.
  const doctorPresent = Boolean(
    queue && queue.doctor_status !== "Unavailable" && queue.doctor_status !== "Off shift",
  );
  const blockedByConsultation = Boolean(
    queue && queue.emergencies_pending > 0 && !queue.on_emergency && queue.current_visit_id,
  );
  const canStartEmergency = Boolean(
    doctorPresent && queue && queue.emergencies_pending > 0 && !queue.on_emergency &&
      !queue.current_visit_id,
  );
  const canCall = Boolean(doctorPresent && queue && !queue.current_visit_id && !queue.on_emergency);
  const waitingVisits = (queue?.visits ?? []).filter((v) => v.status === "waiting");

  const currentVisit = queue?.visits.find((v) => v.visit_id === queue.current_visit_id);
  const doctorStatusLabel = currentVisit
    ? `Doctor: with token ${currentVisit.token_number}`
    : `Doctor: ${queue?.doctor_status ?? "—"}`;
  /** Why nobody is next, from what the server says; the order itself is never worked out here. */
  function nobodyNextReason(): string {
    if (queue?.on_emergency) return "The doctor is with an emergency.";
    if (queue?.doctor_status === "Unavailable") {
      return "Nobody can be called: the doctor is unavailable.";
    }
    if (queue?.doctor_status === "Off shift") {
      return "Nobody can be called: the shift has not started yet.";
    }
    if (queue?.doctor_status === "Break") {
      return "The doctor is on a break. Nobody is next until it ends.";
    }
    if (queue?.next_due) {
      const { token_number, booked_time } = queue.next_due;
      return `Nobody is due yet: token ${token_number} is booked for ${clockTime(booked_time)}.`;
    }
    return waitingVisits.length === 0 ? "Nobody is waiting." : "Next: not decided yet";
  }

  const nextVisit = queue?.visits.find((v) => v.visit_id === queue.next_visit_id);
  const nextLabel = queue?.next_visit_id
    ? `Next: token ${nextVisit?.token_number ?? queue.next_visit_id}`
    : queue?.current_visit_id
      ? "Next: decided after this consultation"
      : queue && queue.emergencies_pending > 0 && !queue.on_emergency
        ? "Next: emergency first"
        : nobodyNextReason();
  const emergencyLabel = queue && queue.emergencies_pending > 0
    ? `${queue.emergencies_pending} ${queue.emergencies_pending === 1 ? "emergency" : "emergencies"} waiting`
    : null;

  const actionsDisabled = connectionLost;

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
            {emergencyLabel && <span className="tag tag-emergency">{emergencyLabel}</span>}
          </h2>
          <p className="next-indicator">{nextLabel}</p>
          <div className="row-actions">
            {queue.doctor_status !== "Unavailable" ? (
              <button
                type="button"
                disabled={actionsDisabled}
                onClick={() => setPending({ kind: "unavailable" })}
              >
                Mark unavailable
              </button>
            ) : (
              <button
                type="button"
                disabled={actionsDisabled}
                onClick={() => setPending({ kind: "available" })}
              >
                Mark available
              </button>
            )}
            <button
              type="button"
              disabled={actionsDisabled || reportEmergency.isPending}
              onClick={() => reportEmergency.start(activeDoctorId, activeDoctorId)}
            >
              {reportEmergency.isPending ? "Working…" : "Report emergency"}
            </button>
            {canStartEmergency && (
              <button
                type="button"
                disabled={actionsDisabled}
                onClick={() => setPending({ kind: "start-emergency" })}
              >
                Start emergency
              </button>
            )}
            {blockedByConsultation && <span className="hint">Finish the current consultation first</span>}
            {queue.on_emergency && (
              <button
                type="button"
                disabled={actionsDisabled}
                onClick={() => setPending({ kind: "finish-emergency" })}
              >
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
                  disabled={actionsDisabled}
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
                    disabled={actionsDisabled}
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
                      disabled={actionsDisabled}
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
          confirmDisabled={connectionLost}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            callNext.start(tokenLabel(pending.visitId), activeDoctorId, pending.visitId);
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
                disabled={!outOfOrderReason.trim() || callOutOfOrder.isPending || connectionLost}
                onClick={() => {
                  callOutOfOrder.start(
                    tokenLabel(pending.visitId), activeDoctorId, pending.visitId,
                    outOfOrderReason.trim(),
                  );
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
          confirmDisabled={connectionLost}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            finish.start(tokenLabel(pending.visitId), activeDoctorId, pending.visitId);
            setPending(null);
          }}
        />
      )}

      {pending?.kind === "start-emergency" && (
        <ConfirmDialog
          title="Start the emergency?"
          message="This doctor will be marked on emergency until it is finished."
          confirmLabel="Start emergency"
          busy={startEmergency.isPending}
          confirmDisabled={connectionLost}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            startEmergency.start(activeDoctorId, activeDoctorId);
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
          confirmDisabled={connectionLost}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            finishEmergency.start(activeDoctorId, activeDoctorId);
            setPending(null);
          }}
        />
      )}

      {pending?.kind === "unavailable" && (
        <ConfirmDialog
          title="Mark this doctor unavailable?"
          message="Nobody can be called in for this doctor until marked available again."
          confirmLabel="Mark unavailable"
          busy={reportUnavailable.isPending}
          confirmDisabled={connectionLost}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            reportUnavailable.start(activeDoctorId, activeDoctorId);
            setPending(null);
          }}
        />
      )}

      {pending?.kind === "available" && (
        <ConfirmDialog
          title="Mark this doctor available?"
          message="Patients can be called in again."
          confirmLabel="Mark available"
          busy={reportAvailable.isPending}
          confirmDisabled={connectionLost}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            reportAvailable.start(activeDoctorId, activeDoctorId);
            setPending(null);
          }}
        />
      )}

      {[callNext, callOutOfOrder, finish, reportEmergency, startEmergency, finishEmergency,
        reportUnavailable, reportAvailable].map((action, i) =>
        action.state.status === "failed" ? (
          <Banner key={i} kind="error">
            {action.state.label}: {action.state.error.message}
          </Banner>
        ) : action.state.status === "unknown" ? (
          <Banner key={i} kind="warning">
            {action.state.label}: not confirmed yet — the connection dropped.{" "}
            <button type="button" onClick={action.tryAgain}>
              Try again
            </button>{" "}
            <button
              type="button"
              onClick={() => {
                action.dismiss();
                queueQuery.refetchNow();
                predictions.refetchNow();
              }}
            >
              Dismiss (check the queue first)
            </button>
          </Banner>
        ) : null,
      )}
    </div>
  );
}
