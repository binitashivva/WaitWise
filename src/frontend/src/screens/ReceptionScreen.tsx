import { useEffect, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api/endpoints";
import { usePolledQuery } from "../hooks/usePolledQuery";
import { usePredictions } from "../hooks/usePredictions";
import { useAction } from "../hooks/useAction";
import { useConnectionLost } from "../hooks/useNetworkStatus";
import { Banner } from "../components/Banner";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { LinkDisplay } from "../components/LinkDisplay";
import { QueueTable } from "../components/QueueTable";
import { TopBar } from "../components/TopBar";
import { PATIENT_TYPE_OPTIONS, toPatientType, type PatientTypeOption } from "../lib/patientType";
import type { Doctor } from "../api/types";

type Pending = { kind: "cancel" | "confirm-no-show"; visitId: string } | null;

export function ReceptionScreen() {
  const { today, setToday } = useAuth();
  const connectionLost = useConnectionLost();
  const doctorsQuery = usePolledQuery(["doctors"], api.doctors);
  const doctors: Doctor[] = doctorsQuery.data ?? [];
  const [doctorId, setDoctorId] = useState<string>("");
  const activeDoctorId = doctorId || doctors[0]?.doctor_id || "";
  const doctor = doctors.find((d) => d.doctor_id === activeDoctorId);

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

  const [patientType, setPatientType] = useState<PatientTypeOption | "">("");
  const [slot, setSlot] = useState("");
  const [pending, setPending] = useState<Pending>(null);

  const register = useAction((requestId: string) =>
    api.registerWalkIn(activeDoctorId, toPatientType(patientType), requestId),
  );
  const book = useAction((requestId: string) =>
    api.bookOnline(activeDoctorId, toPatientType(patientType), slot, requestId),
  );
  const cancel = useAction((requestId: string, visitId: string) => api.cancelVisit(visitId, requestId));
  const arrive = useAction((requestId: string, visitId: string) => api.markArrived(visitId, requestId));
  const confirmNoShow = useAction((requestId: string, visitId: string) =>
    api.confirmNoShow(visitId, requestId),
  );
  const restoreNoShow = useAction((requestId: string, visitId: string) =>
    api.restoreNoShow(visitId, requestId),
  );
  const replaceLink = useAction((requestId: string, visitId: string) => api.replaceLink(visitId, requestId));

  const refetchStatuses = [
    cancel.state.status,
    arrive.state.status,
    confirmNoShow.state.status,
    restoreNoShow.state.status,
  ];
  useEffect(() => {
    if (refetchStatuses.some((s) => s === "done")) {
      queueQuery.refetchNow();
      predictions.refetchNow();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, refetchStatuses);

  const canRegister = Boolean(doctor?.active && queue?.working);

  const linkResult =
    register.state.status === "done"
      ? register.state.result
      : replaceLink.state.status === "done"
        ? replaceLink.state.result
        : book.state.status === "done"
          ? book.state.result
          : null;

  function closeLink() {
    register.reset();
    replaceLink.reset();
    book.reset();
    setPatientType("");
    setSlot("");
    queueQuery.refetchNow();
  }

  return (
    <div className="screen">
      <TopBar title="Reception" />
      {connectionLost && (
        <Banner kind="warning">Lost connection to the server. Showing the last data received.</Banner>
      )}

      {linkResult && (
        <LinkDisplay
          tokenNumber={(linkResult as { token_number?: number }).token_number}
          patientLink={linkResult.patient_link}
          onClose={closeLink}
        />
      )}

      <section className="panel">
        <h2>Doctor</h2>
        <select value={activeDoctorId} onChange={(e) => setDoctorId(e.target.value)}>
          {doctors.map((d) => (
            <option key={d.doctor_id} value={d.doctor_id}>
              {d.doctor_id} ({d.specialization}) {d.active ? "" : "— inactive"}
            </option>
          ))}
        </select>
      </section>

      <section className="panel">
        <h2>Register or book a patient</h2>
        {!canRegister && (
          <Banner kind="info">
            This doctor is not taking new patients right now (inactive or not working today).
          </Banner>
        )}
        <label>
          Patient type
          <select
            value={patientType}
            onChange={(e) => setPatientType(e.target.value as PatientTypeOption | "")}
          >
            <option value="" disabled>
              Choose one
            </option>
            {PATIENT_TYPE_OPTIONS.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </label>
        <div className="form-row">
          <button
            type="button"
            className="primary"
            disabled={!canRegister || !patientType || register.isPending}
            onClick={() => register.start()}
          >
            {register.isPending ? "Registering…" : "Register walk-in"}
          </button>
        </div>
        <label>
          Booking slot
          <input
            type="datetime-local"
            step={300}
            value={slot}
            onChange={(e) => setSlot(e.target.value)}
          />
        </label>
        <div className="form-row">
          <button
            type="button"
            disabled={!canRegister || !patientType || !slot || book.isPending}
            onClick={() => book.start()}
          >
            {book.isPending ? "Booking…" : "Book online slot"}
          </button>
        </div>
        {[register, book].map((action, i) =>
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
      </section>

      {queue && (
        <section className="panel">
          <h2>
            Today's queue {queue.doctor_status && <span className="tag">{queue.doctor_status}</span>}
          </h2>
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
                {visit.status === "booked" && (
                  <button type="button" onClick={() => arrive.start(visit.visit_id)}>
                    Mark arrived
                  </button>
                )}
                {(visit.status === "booked" || visit.status === "waiting") && (
                  <button
                    type="button"
                    onClick={() => setPending({ kind: "cancel", visitId: visit.visit_id })}
                  >
                    Cancel
                  </button>
                )}
                {visit.no_show_flagged && (
                  <>
                    <button
                      type="button"
                      onClick={() => setPending({ kind: "confirm-no-show", visitId: visit.visit_id })}
                    >
                      Confirm no-show
                    </button>
                    <button type="button" onClick={() => restoreNoShow.start(visit.visit_id)}>
                      Restore
                    </button>
                  </>
                )}
                <button type="button" onClick={() => replaceLink.start(visit.visit_id)}>
                  Replace link
                </button>
              </div>
            )}
          />
        </section>
      )}

      {pending && (
        <ConfirmDialog
          title={pending.kind === "cancel" ? "Cancel this visit?" : "Confirm no-show?"}
          message={
            pending.kind === "cancel"
              ? "The patient will be removed from the queue."
              : "This marks the patient as a confirmed no-show. This can be undone with Restore."
          }
          confirmLabel={pending.kind === "cancel" ? "Cancel visit" : "Confirm no-show"}
          busy={cancel.isPending || confirmNoShow.isPending}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            if (pending.kind === "cancel") cancel.start(pending.visitId);
            else confirmNoShow.start(pending.visitId);
            setPending(null);
          }}
        />
      )}
    </div>
  );
}
