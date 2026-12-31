import { useEffect, useRef, useState } from "react";
import * as api from "../../api/endpoints";
import type { Hours } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { useAction } from "../../hooks/useAction";
import { usePolledQuery } from "../../hooks/usePolledQuery";
import { hoursText } from "../../lib/auditText";
import { formatDate, WEEKDAY_NAMES, weekdayOf } from "../../lib/format";
import { ActionOutcome, useReloadAfter, type TabProps } from "./ActionOutcome";
import { HoursEditor } from "./HoursEditor";

type Target = { kind: "weekly"; weekday: number } | { kind: "date"; date: string };
interface Editor {
  opened: number;
  doctorId: string; // frozen when the editor opens, like the day
  target: Target;
  initial: Hours | null;
  usual?: Hours | null;
}

export function HoursTab({ active, connectionLost }: TabProps) {
  const { today } = useAuth();
  const doctors = usePolledQuery(["admin-doctors"], api.adminDoctors, { enabled: active });
  const [doctorId, setDoctorId] = useState("");
  const first = doctors.data?.[0]?.doctor_id;
  useEffect(() => {
    if (first) setDoctorId((chosen) => chosen || first); // chosen once; a refresh cannot move it
  }, [first]);

  const schedule = usePolledQuery(
    ["schedule", doctorId],
    (auto) => api.schedule(doctorId, auto),
    { enabled: active && Boolean(doctorId) },
  );
  const data = schedule.data;

  const [editor, setEditor] = useState<Editor | null>(null);
  const [date, setDate] = useState("");
  const [kept, setKept] = useState<{ doctorId: string; dates: string[] } | null>(null);
  const openedRef = useRef(0);

  const save = useAction(
    async (requestId: string, doctor: string, target: Target, hours: Hours | null,
      opened: number) => {
      if (target.kind === "weekly") {
        const answer = await api.setWeeklyHours(doctor, target.weekday, hours, requestId);
        setKept({ doctorId: doctor, dates: answer.dates_with_a_queue });
      } else {
        await api.setDateHours(doctor, target.date, hours, requestId);
      }
      return opened;
    },
  );
  useReloadAfter(save.state.status, schedule.refetchNow);

  // Close the editor that was saved; a refused one stays open to be corrected.
  const savedEditor = save.state.status === "done" ? save.state.result : null;
  useEffect(() => {
    if (savedEditor !== null) setEditor((e) => (e?.opened === savedEditor ? null : e));
  }, [savedEditor]);

  const weekly = (weekday: number) =>
    data?.weekly.find((row) => row.weekday === weekday)?.hours ?? null;
  const exception = (day: string) => data?.dates.find((row) => row.date === day);

  /** A refusal belongs to the editor it came from. */
  function clearRefusal() {
    if (save.state.status === "failed") save.dismiss();
  }

  function open(target: Target) {
    clearRefusal();
    openedRef.current += 1;
    const base = { opened: openedRef.current, doctorId, target };
    if (target.kind === "weekly") {
      setEditor({ ...base, initial: weekly(target.weekday) });
    } else {
      const usual = weekly(weekdayOf(target.date));
      const own = exception(target.date);
      setEditor({ ...base, initial: own ? own.hours : usual, usual });
    }
  }

  const dayName = (target: Target) =>
    target.kind === "weekly" ? `${WEEKDAY_NAMES[target.weekday]}s` : formatDate(target.date);
  const blocked =
    connectionLost || save.state.status === "pending" || save.state.status === "unknown";

  return (
    <>
      <ActionOutcome action={save} retryable check="the hours" />

      <section className="panel">
        <h2>Working hours</h2>
        <label>
          Doctor
          <select
            value={doctorId}
            onChange={(e) => {
              setDoctorId(e.target.value);
              setEditor(null);
              setKept(null);
              setDate("");
            }}
          >
            {(doctors.data ?? []).map((d) => (
              <option key={d.doctor_id} value={d.doctor_id}>
                {d.doctor_id} ({d.specialization}) {d.active ? "" : "— inactive"}
              </option>
            ))}
          </select>
        </label>

        {!data && <p>{schedule.isError ? "Could not load the hours." : "Loading…"}</p>}
        {data && (
          <>
            <h3>Usual week</h3>
            <table className="queue-table">
              <tbody>
                {WEEKDAY_NAMES.map((name, weekday) => (
                  <tr key={name} data-testid={`weekday-row-${weekday}`}>
                    <td>{name}</td>
                    <td>{weekly(weekday) ? hoursText(weekly(weekday)) : "Day off"}</td>
                    <td>
                      <button type="button" onClick={() => open({ kind: "weekly", weekday })}>
                        Change {name}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            {kept && kept.doctorId === doctorId && kept.dates.length > 0 && (
              <div className="admin-form" data-testid="kept-dates">
                <p>
                  These dates already have a queue and kept their old hours. Change them one at a
                  time if needed.
                </p>
                <div className="row-actions">
                  {kept.dates.map((day) => (
                    <button
                      key={day}
                      type="button"
                      disabled={!exception(day)} // until the reload shows the hours it kept
                      onClick={() => open({ kind: "date", date: day })}
                    >
                      Open {formatDate(day)}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <h3>Single dates</h3>
            {data.dates.length === 0 && <p className="empty-state">No date has its own hours.</p>}
            <table className="queue-table">
              <tbody>
                {data.dates.map((row) => (
                  <tr key={row.date} data-testid={`date-row-${row.date}`}>
                    <td>{formatDate(row.date)}</td>
                    <td>{row.hours ? hoursText(row.hours) : "Day off"}</td>
                    <td>
                      <button type="button"
                        onClick={() => open({ kind: "date", date: row.date })}>
                        Change
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="break-row">
              <label>
                Change one date
                <input type="date" min={today ?? undefined} value={date}
                  onChange={(e) => setDate(e.target.value)} />
              </label>
              <button
                type="button"
                disabled={!date || !today || date < today}
                onClick={() => open({ kind: "date", date })}
              >
                Open date
              </button>
            </div>
          </>
        )}

        {editor && (
          <HoursEditor
            key={editor.opened}
            title={`${editor.doctorId}: hours on ${dayName(editor.target)}`}
            initial={editor.initial}
            usual={editor.usual}
            blocked={blocked}
            onCancel={() => {
              clearRefusal();
              setEditor(null);
            }}
            onSave={(hours) => {
              if (editor.target.kind === "weekly") setKept(null);
              save.start(
                `${editor.doctorId} hours on ${dayName(editor.target)}`,
                editor.doctorId, editor.target, hours, editor.opened,
              );
            }}
          />
        )}
      </section>
    </>
  );
}
