import { useEffect, useRef } from "react";
import { me } from "../api/endpoints";

const MIN_INTERVAL_MS = 5 * 60 * 1000;

/** A real click or key press keeps the session alive, but sends at most one request every
 * 5 minutes -- so a busy screen does not hammer the server. */
export function useHeartbeat(enabled: boolean): void {
  const lastSentRef = useRef(0);

  useEffect(() => {
    if (!enabled) return;

    const onActivity = () => {
      const now = Date.now();
      if (now - lastSentRef.current < MIN_INTERVAL_MS) return;
      lastSentRef.current = now;
      me(false).catch(() => {
        /* a failed heartbeat is not itself an error worth surfacing */
      });
    };

    window.addEventListener("pointerdown", onActivity);
    window.addEventListener("keydown", onActivity);
    return () => {
      window.removeEventListener("pointerdown", onActivity);
      window.removeEventListener("keydown", onActivity);
    };
  }, [enabled]);
}
