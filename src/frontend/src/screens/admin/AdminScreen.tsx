import { useEffect, useState } from "react";
import * as api from "../../api/endpoints";
import { useAuth } from "../../auth/AuthContext";
import { Banner } from "../../components/Banner";
import { TopBar } from "../../components/TopBar";
import { useConnectionLost } from "../../hooks/useNetworkStatus";
import { usePolledQuery } from "../../hooks/usePolledQuery";
import { DoctorsTab } from "./DoctorsTab";
import { HistoryTab } from "./HistoryTab";
import { HoursTab } from "./HoursTab";
import { StaffTab } from "./StaffTab";

const TABS = [
  { id: "staff", label: "Staff", Tab: StaffTab },
  { id: "doctors", label: "Doctors", Tab: DoctorsTab },
  { id: "hours", label: "Working hours", Tab: HoursTab },
  { id: "history", label: "History", Tab: HistoryTab },
];

/** Admin only. It never asks for a live queue or an estimate. */
export function AdminScreen() {
  const { setToday } = useAuth();
  const connectionLost = useConnectionLost();
  const [current, setCurrent] = useState("staff");
  // A tab stays mounted once opened, so switching never loses an action's outcome.
  const [opened, setOpened] = useState<string[]>(["staff"]);

  // There is no queue here to carry the date, so ask who is signed in: the server's date moves
  // on after midnight, and this automatic request never counts as activity.
  const me = usePolledQuery(["me"], api.me);
  const serverToday = me.data?.today;
  useEffect(() => {
    if (serverToday) setToday(serverToday);
  }, [serverToday, setToday]);

  return (
    <div className="screen">
      <TopBar title="Admin" />
      {connectionLost && (
        <Banner kind="warning">Lost connection to the server. Showing the last data received.</Banner>
      )}
      <nav className="tabs">
        {TABS.map(({ id, label }) => (
          <button
            key={id}
            type="button"
            aria-pressed={current === id}
            onClick={() => {
              setCurrent(id);
              setOpened((ids) => (ids.includes(id) ? ids : [...ids, id]));
            }}
          >
            {label}
          </button>
        ))}
      </nav>
      {TABS.filter(({ id }) => opened.includes(id)).map(({ id, Tab }) => (
        <div key={id} hidden={current !== id}>
          <Tab active={current === id} connectionLost={connectionLost} />
        </div>
      ))}
    </div>
  );
}
