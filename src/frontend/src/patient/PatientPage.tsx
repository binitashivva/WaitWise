import { useCallback, useEffect, useRef, useState } from "react";
import { fetchVisit, type PatientVisit } from "./api";
import { TEXT } from "./text";

const REFRESH_MS = 60_000;
const STALE_MS = 2 * 60_000;
const TIMEOUT_MS = 15_000;

/** When an answer arrived, on both of the phone's clocks. Only time elapsed is ever taken from
 * them: the server's times are never compared with the phone's. */
interface Arrival {
  wall: number; // keeps counting while the phone sleeps
  steady: number; // unaffected if someone changes the phone's time
}

const arrivedNow = (): Arrival => ({ wall: Date.now(), steady: performance.now() });
const isStale = (at: Arrival) =>
  Math.max(Date.now() - at.wall, performance.now() - at.steady) >= STALE_MS;

export function PatientPage({ code }: { code: string | null }) {
  const [last, setLast] = useState<{ visit: PatientVisit; at: Arrival } | null>(null);
  const [invalid, setInvalid] = useState(code === null);
  const [offline, setOffline] = useState(false);
  const [busy, setBusy] = useState(false);
  const [, setTick] = useState(0);
  const running = useRef<AbortController | null>(null);

  /** `replace`: give up on a request already on its way (it may be from before the phone slept).
   * Otherwise a second call while one is running does nothing. */
  const load = useCallback(
    async (replace = false) => {
      if (code === null || (running.current && !replace)) return;
      running.current?.abort();
      const controller = new AbortController();
      running.current = controller;
      setBusy(true);
      const timeout = setTimeout(() => controller.abort(), TIMEOUT_MS);
      const answer = await fetchVisit(code, controller.signal);
      clearTimeout(timeout);
      if (running.current !== controller) return; // an older request: its answer is dropped
      running.current = null;
      setBusy(false);
      if (answer.kind === "ok") {
        setLast({ visit: answer.visit, at: arrivedNow() });
        setOffline(false);
      } else if (answer.kind === "invalid") {
        setLast(null);
        setInvalid(true);
      } else {
        setOffline(true);
      }
    },
    [code],
  );

  useEffect(() => {
    if (invalid) return;
    void load(true);
    const refresh = setInterval(() => void load(), REFRESH_MS);
    const age = setInterval(() => setTick((n) => n + 1), 5_000);
    const reopened = () => {
      if (document.visibilityState !== "visible") return;
      setTick((n) => n + 1);
      void load(true);
    };
    document.addEventListener("visibilitychange", reopened);
    window.addEventListener("pageshow", reopened);
    return () => {
      clearInterval(refresh);
      clearInterval(age);
      document.removeEventListener("visibilitychange", reopened);
      window.removeEventListener("pageshow", reopened);
      running.current?.abort();
      running.current = null;
    };
  }, [invalid, load]);

  let body;
  if (invalid) {
    body = <p role="alert">{TEXT.invalid}</p>;
  } else {
    // Only the token and booked time are kept once what we have may be out of date.
    const current = last && !offline && !isStale(last.at) ? last.visit : null;
    body = (
      <>
        {last && (
          <p className="token">
            {TEXT.token} <strong>{last.visit.token_number}</strong>
          </p>
        )}
        {offline ? (
          <div role="alert">
            <p>{TEXT.offline}</p>
            <button type="button" disabled={busy} onClick={() => void load()}>
              {TEXT.tryAgain}
            </button>
          </div>
        ) : current ? (
          <Status visit={current} />
        ) : (
          <p role="status">{TEXT.loading}</p>
        )}
        {last?.visit.booked_time && <p>{TEXT.booked(last.visit.booked_time)}</p>}
        {current?.status === "waiting" && current.last_updated && (
          <p className="updated">{TEXT.updated(current.last_updated)}</p>
        )}
      </>
    );
  }

  return (
    <main className="patient">
      <h1>{TEXT.heading}</h1>
      {body}
    </main>
  );
}

function Status({ visit }: { visit: PatientVisit }) {
  const waiting = visit.status === "waiting";
  return (
    <div aria-live="polite">
      <p className="status">{TEXT.status[visit.status]}</p>
      {waiting && visit.waiting_range && (
        <section className="estimate-box">
          <h2>{TEXT.estimatedStart}</h2>
          <p className="range">{TEXT.range(visit.waiting_range.from, visit.waiting_range.to)}</p>
          <p>{TEXT.isEstimate}</p>
          {visit.rough_estimate && <p className="rough">{TEXT.rough}</p>}
        </section>
      )}
      {waiting && !visit.waiting_range && <p>{TEXT.noEstimate}</p>}
      {waiting && visit.patients_ahead !== null && <p>{TEXT.ahead(visit.patients_ahead)}</p>}
    </div>
  );
}
