import { useCallback, useRef, useState } from "react";
import { newRequestId } from "../lib/requestId";
import { ApiError, UnknownResultError } from "../api/client";

const RETRY_DELAYS_MS = [1000, 2000, 4000];

export type ActionState<T = unknown> =
  | { status: "idle" }
  | { status: "pending" }
  | { status: "done"; result: T }
  | { status: "failed"; error: ApiError }
  | { status: "unknown"; error: UnknownResultError }; // may or may not have happened

/**
 * Runs a staff action with a single request_id for its whole lifetime, including automatic
 * retries. A dropped connection or timeout is never reported as failure: it retries a few times
 * on its own, then offers `tryAgain()`, which reuses the same id so a late success and a retry
 * can never both go through.
 */
export function useAction<Args extends unknown[], T>(
  run: (requestId: string, ...args: Args) => Promise<T>,
) {
  const [state, setState] = useState<ActionState<T>>({ status: "idle" });
  const requestIdRef = useRef<string | null>(null);
  const argsRef = useRef<Args | null>(null);

  const attempt = useCallback(
    async (requestId: string, attemptNumber: number, args: Args) => {
      try {
        const result = await run(requestId, ...args);
        setState({ status: "done", result });
      } catch (error) {
        if (error instanceof UnknownResultError) {
          if (attemptNumber < RETRY_DELAYS_MS.length) {
            await new Promise((r) => setTimeout(r, RETRY_DELAYS_MS[attemptNumber]));
            await attempt(requestId, attemptNumber + 1, args);
            return;
          }
          setState({ status: "unknown", error });
        } else if (error instanceof ApiError) {
          setState({ status: "failed", error });
        } else {
          throw error;
        }
      }
    },
    [run],
  );

  const start = useCallback(
    (...args: Args) => {
      const requestId = newRequestId();
      requestIdRef.current = requestId;
      argsRef.current = args;
      setState({ status: "pending" });
      void attempt(requestId, 0, args);
    },
    [attempt],
  );

  const tryAgain = useCallback(() => {
    if (!requestIdRef.current || !argsRef.current) return;
    setState({ status: "pending" });
    void attempt(requestIdRef.current, 0, argsRef.current);
  }, [attempt]);

  const reset = useCallback(() => setState({ status: "idle" }), []);

  return { state, start, tryAgain, reset, isPending: state.status === "pending" };
}
