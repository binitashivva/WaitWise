import { useEffect, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import * as api from "../api/endpoints";
import { usePolledQuery } from "../hooks/usePolledQuery";
import { usePredictions } from "../hooks/usePredictions";
import { useAction, type ActionState } from "../hooks/useAction";
import { useConnectionLost } from "../hooks/useNetworkStatus";
import { Banner } from "../components/Banner";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { LinkDisplay } from "../components/LinkDisplay";
import { QueueTable } from "../components/QueueTable";
import { TopBar } from "../components/TopBar";
import { addDays, formatDate } from "../lib/format";
import { PATIENT_TYPE_OPTIONS, toPatientType, type PatientTypeOption } from "../lib/patientType";
import type { Doctor } from "../api/types";

type Pending = { kind: "cancel" | "confirm-no-show"; visitId: string; tokenNumber: number } | null;
type LinkKind = "register" | "book" | "replace";
/** Built from the request's own frozen arguments, so a link is never shown beside another
 * patient's token or doctor. */
type LinkResult = { doctorId: string; day: string; tokenNumber: number; patientLink: string };

export function ReceptionScreen() {
  const { today, setToday } = useAuth();
  const connectionLost = useConnectionLost();
  const doctorsQuery = usePolledQuery(["doctors"], api.doctors);
  const doctors: Doctor[] = doctorsQuery.data ?? [];
  const [doctorId, setDoctorId] = useState<string>("");
  const activeDoctorId = doctorId || doctors[0]?.doctor_id || "";
  const doctor = doctors.find((d) => d.doctor_id === activeDoctorId);

  // null is "today" itself, so the screen follows the server past midnight. A chosen day that
  // has since become today (or passed) is today too.
  const [chosenDay, setChosenDay] = useState<string | null>(null);
  const viewDay = chosenDay && today && chosenDay > today ? chosenDay : (today ?? "");
  const isFuture = viewDay !== (today ?? "");

  const queueQuery = usePolledQuery(
    ["queue", activeDoctorId, viewDay],
    (auto) => api.queue(activeDoctorId, viewDay, auto),
    { enabled: Boolean(activeDoctorId && viewDay) },
  );
  const queue = queueQuery.data;
  useEffect(() => {
    if (queue?.today) setToday(queue.today);
  }, [queue?.today, setToday]);

  // Kept while another day's queue loads, so the day list does not empty itself.
  const [lastDay, setLastDay] = useState<string | null>(null);
  useEffect(() => {
    if (queue?.last_bookable_day) setLastDay(queue.last_bookable_day);
  }, [queue?.last_bookable_day]);
  const futureDays: string[] = [];
  for (let day = today ? addDays(today, 1) : ""; day && lastDay && day <= lastDay;
    day = addDays(day, 1)) {
    futureDays.push(day);
  }

  const predictions = usePredictions(
    activeDoctorId,
    viewDay,
    Boolean(activeDoctorId && viewDay) && !isFuture, // a future day has no estimates
    connectionLost,
  );

  const [patientType, setPatientType] = useState<PatientTypeOption | "">("");
  const [slotTime, setSlotTime] = useState("");
  const [pending, setPending] = useState<Pending>(null);

  const refreshAfterAction = () => {
    queueQuery.refetchNow();
    if (!isFuture) predictions.refetchNow();
  };

  const register = useAction(
    async (requestId: string, doctorId: string, patientType: PatientTypeOption | "",
      day: string): Promise<LinkResult> => {
      const made = await api.registerWalkIn(doctorId, toPatientType(patientType), requestId);
      return { doctorId, day, tokenNumber: made.token_number, patientLink: made.patient_link };
    },
  );
  const book = useAction(
    async (requestId: string, doctorId: string, patientType: PatientTypeOption | "",
      slot: string): Promise<LinkResult> => {
      const made = await api.bookOnline(doctorId, toPatientType(patientType), slot, requestId);
      return { doctorId, day: slot.slice(0, 10), tokenNumber: made.token_number, patientLink: made.patient_link };
    },
  );
  const cancel = useAction((requestId: string, visitId: string) => api.cancelVisit(visitId, requestId));
  const arrive = useAction((requestId: string, visitId: string) => api.markArrived(visitId, requestId));
  const confirmNoShow = useAction((requestId: string, visitId: string) =>
    api.confirmNoShow(visitId, requestId),
  );
  const restoreNoShow = useAction((requestId: string, visitId: string) =>
    api.restoreNoShow(visitId, requestId),
  );
  const replaceLink = useAction(
    async (requestId: string, visitId: string, doctorId: string, tokenNumber: number,
      day: string): Promise<LinkResult> => {
      const made = await api.replaceLink(visitId, requestId);
      return { doctorId, day, tokenNumber, patientLink: made.patient_link };
    },
  );

  const refetchStatuses = [
    cancel.state.status,
    arrive.state.status,
    confirmNoShow.state.status,
    restoreNoShow.state.status,
    register.state.status,
    book.state.status,
    replaceLink.state.status,
  ];
  useEffect(() => {
    if (refetchStatuses.some((s) => s === "done" || s === "failed")) refreshAfterAction();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, refetchStatuses);

  const doctorActive = Boolean(doctor?.active);
  const canRegisterWalkIn = Boolean(doctorActive && queue?.working);
  const canBook = doctorActive;

  // The box shows the finished result of whichever of these was started or retried last. One
  // still running is left alone, and its box appears when it finishes.
  const linkActions = { register, book, replace: replaceLink };
  const [linkOrder, setLinkOrder] = useState<LinkKind[]>([]);
  const shownKind = linkOrder.find((kind) => linkActions[kind].state.status === "done");
  const shownState = shownKind ? linkActions[shownKind].state : null;
  const linkResult = shownState?.status === "done" ? shownState.result : null;

  /** Call only for a start that was accepted: an ignored one must change nothing. */
  function linkStarted(kind: LinkKind) {
    setLinkOrder((order) => [kind, ...order.filter((k) => k !== kind)]);
    for (const [other, action] of Object.entries(linkActions)) {
      if (other !== kind && action.state.status === "done") action.reset();
    }
  }

  function clearLinkBox() {
    if (shownKind) linkActions[shownKind].reset();
  }

  /** Names what an action is about, with its day when that is not today. */
  const dayNote = isFuture ? `, ${formatDate(viewDay)}` : "";

  function startRegister() {
    const started = register.start(
      activeDoctorId, activeDoctorId, patientType, today ?? "");
    if (started) linkStarted("register");
  }

  function startBook() {
    const started = book.start(
      `${activeDoctorId}${dayNote}`, activeDoctorId, patientType, `${viewDay}T${slotTime}`);
    if (started) linkStarted("book");
  }

  function startReplace(visitId: string, tokenNumber: number) {
    const started = replaceLink.start(
      `token ${tokenNumber}${dayNote}`, visitId, activeDoctorId, tokenNumber, viewDay);
    if (started) linkStarted("replace");
  }

  function closeLink() {
    clearLinkBox();
    setPatientType("");
    setSlotTime("");
    refreshAfterAction();
  }

  // Changing the doctor or the day clears only a finished link box.
  function changeDoctor(next: string) {
    clearLinkBox();
    setDoctorId(next);
  }

  function changeDay(next: string | null) {
    clearLinkBox();
    setPending(null);
    setSlotTime("");
    setChosenDay(next);
  }

  const currentVisit = queue?.visits.find((v) => v.visit_id === queue.current_visit_id);
  const statusBadge = currentVisit ? `with token ${currentVisit.token_number}` : queue?.doctor_status;

  function renderActionBanner(
    action: { state: ActionState; tryAgain: () => void; dismiss: () => void },
    key: string,
    retry: () => void = action.tryAgain,
  ) {
    if (action.state.status === "failed") {
      return (
        <Banner key={key} kind="error">
          {action.state.label}: {action.state.error.message}
        </Banner>
      );
    }
    if (action.state.status === "unknown") {
      return (
        <Banner key={key} kind="warning">
          {action.state.label}: not confirmed yet — the connection dropped.{" "}
          <button type="button" onClick={retry}>
            Try again
          </button>{" "}
          <button
            type="button"
            onClick={() => {
              action.dismiss();
              refreshAfterAction();
            }}
          >
            Dismiss (check the queue first)
          </button>
        </Banner>
      );
    }
    return null;
  }

  return (
    <div className="screen">
      <TopBar title="Reception" />
      {connectionLost && (
        <Banner kind="warning">Lost connection to the server. Showing the last data received.</Banner>
      )}

      {linkResult && (
        <LinkDisplay
          key={linkResult.patientLink}
          doctorId={linkResult.doctorId}
          tokenNumber={linkResult.tokenNumber}
          date={linkResult.day !== today ? linkResult.day : undefined}
          patientLink={linkResult.patientLink}
          onClose={closeLink}
        />
      )}

      <section className="panel">
        <h2>Doctor</h2>
        <select value={activeDoctorId} onChange={(e) => changeDoctor(e.target.value)}>
          {doctors.map((d) => (
            <option key={d.doctor_id} value={d.doctor_id}>
              {d.doctor_id} ({d.specialization}) {d.active ? "" : "— inactive"}
            </option>
          ))}
        </select>
        <label>
          Day
          <select
            aria-label="Day"
            value={isFuture ? viewDay : ""}
            onChange={(e) => changeDay(e.target.value || null)}
          >
            <option value="">Today{today ? ` (${formatDate(today)})` : ""}</option>
            {futureDays.map((day) => (
              <option key={day} value={day}>
                {formatDate(day)}
              </option>
            ))}
          </select>
        </label>
      </section>

      {isFuture && (
        <Banner kind="warning">
          Showing {formatDate(viewDay)}, not today.{" "}
          <button type="button" onClick={() => changeDay(null)}>
            Back to today
          </button>
        </Banner>
      )}

      <section className="panel">
        <h2>Register or book a patient</h2>
        {!doctorActive && (
          <Banner kind="info">This doctor is inactive and cannot take new patients.</Banner>
        )}
        {isFuture && queue && !queue.working && (
          <Banner kind="info">This doctor does not work on {formatDate(viewDay)}.</Banner>
        )}
        {!isFuture && doctorActive && !canRegisterWalkIn && (
          <Banner kind="info">
            Walk-ins cannot register: this doctor is not working today. Bookings for another day
            are still allowed: choose the day above.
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
        {!isFuture && (
          <div className="form-row">
            <button
              type="button"
              className="primary"
              disabled={!canRegisterWalkIn || !patientType || register.isPending || connectionLost}
              onClick={startRegister}
            >
              {register.isPending ? "Working…" : "Register walk-in"}
            </button>
          </div>
        )}
        <label>
          Booking time on {isFuture ? formatDate(viewDay) : "today"}
          <input
            type="time"
            step={300}
            value={slotTime}
            onChange={(e) => setSlotTime(e.target.value)}
          />
        </label>
        <div className="form-row">
          <button
            type="button"
            disabled={!canBook || !patientType || !slotTime || !viewDay || book.isPending || connectionLost}
            onClick={startBook}
          >
            {book.isPending ? "Working…" : "Book online slot"}
          </button>
        </div>
        {renderActionBanner(register, "register", () => {
          register.tryAgain();
          linkStarted("register");
        })}
        {renderActionBanner(book, "book", () => {
          book.tryAgain();
          linkStarted("book");
        })}
      </section>

      {queue && (
        <section className="panel">
          <h2>
            {isFuture ? `Bookings for ${formatDate(viewDay)}` : "Today's queue"}{" "}
            {statusBadge && <span className="tag">{statusBadge}</span>}
          </h2>
          <QueueTable
            visits={queue.visits}
            predictionsByVisit={predictions.byVisit}
            predictionsLoading={predictions.isLoading}
            predictionsFetching={predictions.isFetching}
            outOfDate={predictions.outOfDate}
            computedAt={predictions.computedAt}
            currentVisitId={queue.current_visit_id}
            bookingsOnly={isFuture}
            renderActions={(visit) => (
              <div className="row-actions">
                {!isFuture && visit.status === "booked" && (
                  <button
                    type="button"
                    disabled={connectionLost || arrive.isPending}
                    onClick={() => arrive.start(`token ${visit.token_number}${dayNote}`, visit.visit_id)}
                  >
                    {arrive.isPending ? "Working…" : "Mark arrived"}
                  </button>
                )}
                {(visit.status === "booked" || visit.status === "waiting") && (
                  <button
                    type="button"
                    disabled={connectionLost}
                    onClick={() => setPending({
                      kind: "cancel", visitId: visit.visit_id, tokenNumber: visit.token_number,
                    })}
                  >
                    Cancel
                  </button>
                )}
                {visit.no_show_flagged && (
                  <button
                    type="button"
                    disabled={connectionLost}
                    onClick={() => setPending({
                      kind: "confirm-no-show", visitId: visit.visit_id, tokenNumber: visit.token_number,
                    })}
                  >
                    Confirm no-show
                  </button>
                )}
                {visit.status === "no_show" && (
                  <button
                    type="button"
                    disabled={connectionLost || restoreNoShow.isPending}
                    onClick={() => restoreNoShow.start(`token ${visit.token_number}${dayNote}`, visit.visit_id)}
                  >
                    {restoreNoShow.isPending ? "Working…" : "Restore"}
                  </button>
                )}
                <button
                  type="button"
                  disabled={connectionLost || replaceLink.isPending}
                  onClick={() => startReplace(visit.visit_id, visit.token_number)}
                >
                  {replaceLink.isPending ? "Working…" : "Replace link"}
                </button>
              </div>
            )}
          />
          {renderActionBanner(arrive, "arrive")}
          {renderActionBanner(cancel, "cancel")}
          {renderActionBanner(confirmNoShow, "confirm-no-show")}
          {renderActionBanner(restoreNoShow, "restore")}
        </section>
      )}
      {/* outside the queue panel, which is absent while another doctor's queue loads */}
      {renderActionBanner(replaceLink, "replace", () => {
        replaceLink.tryAgain();
        linkStarted("replace");
      })}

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
          confirmDisabled={connectionLost}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            const label = `token ${pending.tokenNumber}${dayNote}`;
            if (pending.kind === "cancel") cancel.start(label, pending.visitId);
            else confirmNoShow.start(label, pending.visitId);
            setPending(null);
          }}
        />
      )}
    </div>
  );
}
