import { useAuth } from "../auth/AuthContext";
import { formatDate } from "../lib/format";
import { SignOutRefusal } from "./SignOutRefusal";

interface TopBarProps {
  title: string;
}

export function TopBar({ title }: TopBarProps) {
  const { identity, today, logout } = useAuth();
  return (
    <>
      <header className="top-bar">
        <h1>{title}</h1>
        <div className="top-bar-right">
          {today && <span className="today" title={today}>{formatDate(today)}</span>}
          {identity && <span className="whoami">{identity.username} · {identity.role}</span>}
          <button type="button" onClick={() => void logout()}>
            Sign out
          </button>
        </div>
      </header>
    <SignOutRefusal />
    </>
  );
}
