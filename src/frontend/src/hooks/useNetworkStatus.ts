import { useEffect, useState } from "react";
import { getLastOkAt, onNetworkOk } from "../api/client";

const LOST_AFTER_MS = 3 * 60 * 1000;

/** True once 3 minutes have passed with no successful response from the server. */
export function useConnectionLost(): boolean {
  const [lost, setLost] = useState(() => Date.now() - getLastOkAt() > LOST_AFTER_MS);

  useEffect(() => {
    const check = () => setLost(Date.now() - getLastOkAt() > LOST_AFTER_MS);
    const unsubscribe = onNetworkOk(check);
    const timer = setInterval(check, 5_000);
    return () => {
      unsubscribe();
      clearInterval(timer);
    };
  }, []);

  return lost;
}
