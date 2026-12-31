import { useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import * as api from "../../api/endpoints";
import { SESSION_EXPIRED_EVENT } from "../../api/queryClient";
import { Banner } from "../../components/Banner";
import { usePolledQuery } from "../../hooks/usePolledQuery";
import { actionText, changeText } from "../../lib/auditText";
import { clockTime, formatDate } from "../../lib/format";
import type { TabProps } from "./ActionOutcome";

export const PAGE_SIZE = 50;

export function HistoryTab({ active, connectionLost }: TabProps) {
  const [view, setView] = useState<"actions" | "changes">("actions");
  return (
    <section className="panel">
      <h2>History</h2>
      <nav className="tabs">
        <button type="button" aria-pressed={view === "actions"} onClick={() => setView("actions")}>
          Queue actions
        </button>
        <button type="button" aria-pressed={view === "changes"} onClick={() => setView("changes")}>
          Admin changes
        </button>
      </nav>
      <div hidden={view !== "actions"}>
        <HistoryList name="actions" fetchPage={api.auditActions} text={actionText}
          active={active && view === "actions"} connectionLost={connectionLost} />
      </div>
      <div hidden={view !== "changes"}>
        <HistoryList name="changes" fetchPage={api.auditChanges} text={changeText}
          active={active && view === "changes"} connectionLost={connectionLost} />
      </div>
    </section>
  );
}

/** Newest first. A refresh never moves the list: new entries wait behind a button. */
function HistoryList<T extends { id: number; at: string }>({
  name, fetchPage, text, active, connectionLost,
}: {
  name: string;
  fetchPage: (beforeId: number | null, limit: number, auto: boolean) => Promise<T[]>;
  text: (entry: T) => string;
} & TabProps) {
  const latest = usePolledQuery(
    ["audit", name],
    (auto) => fetchPage(null, PAGE_SIZE, auto),
    { enabled: active },
  );
  const [shown, setShown] = useState<T[] | null>(null);
  const [older, setOlder] = useState(false); // is there more to load?
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const running = useRef(false);
  const restarts = useRef(0); // an older page belongs to the list it was asked for

  useEffect(() => {
    if (shown === null && latest.data) {
      setShown(latest.data);
      setOlder(latest.data.length === PAGE_SIZE);
    }
  }, [shown, latest.data]);

  if (shown === null) {
    return <p>{latest.isError ? "Could not load the history." : "Loading…"}</p>;
  }
  const newest = shown[0]?.id ?? 0;
  const fresh = (latest.data ?? []).filter((entry) => entry.id > newest);
  const gap = fresh.length === PAGE_SIZE; // there may be more in between: start again

  async function loadOlder() {
    if (running.current || !shown?.length) return;
    running.current = true;
    setLoading(true);
    setFailed(false);
    const askedFor = restarts.current;
    const dropped = () => restarts.current !== askedFor;
    try {
      const page = await fetchPage(shown[shown.length - 1].id, PAGE_SIZE, false);
      if (dropped()) return; // joined on, it would leave a silent gap
      setShown((list) => [...(list ?? []), ...page]);
      setOlder(page.length === PAGE_SIZE);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
      }
      if (!dropped()) setFailed(true);
    } finally {
      if (!dropped()) {
        running.current = false;
        setLoading(false);
      }
    }
  }

  return (
    <>
      {fresh.length > 0 && (
        <button
          type="button"
          onClick={() => {
            setShown(gap ? fresh : [...fresh, ...shown]);
            if (!gap) return;
            // Starting again: give up on any older page still on its way.
            restarts.current += 1;
            running.current = false;
            setLoading(false);
            setFailed(false);
            setOlder(true);
          }}
        >
          Show {gap ? `${PAGE_SIZE} or more` : fresh.length} new{" "}
          {fresh.length === 1 ? "entry" : "entries"}
        </button>
      )}
      {shown.length === 0 && <p className="empty-state">Nothing yet.</p>}
      <ul className="history-list" data-testid={`history-${name}`}>
        {shown.map((entry) => (
          <li key={entry.id}>
            <span className="history-time">
              {formatDate(entry.at)} {clockTime(entry.at)}
            </span>
            {text(entry)}
          </li>
        ))}
      </ul>
      {failed && <Banner kind="error">Could not load older entries. Try again.</Banner>}
      {older && (
        <button type="button" disabled={loading || connectionLost} onClick={() => void loadOlder()}>
          {loading ? "Loading…" : "Load older"}
        </button>
      )}
    </>
  );
}
