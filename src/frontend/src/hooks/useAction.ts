import { useCallback, useEffect, useRef, useState } from "react";
import { newRequestId } from "../lib/requestId";
import { ApiError, UnknownResultError } from "../api/client";

const RETRY_DELAYS_MS = [1000, 2000, 4000];

export type ActionState<T = unknown> =
  | { status: "idle" }
  | { status: "pending"; label: string }
  | { status: "done"; result: T; label: string }
  | { status: "failed"; error: ApiError; label: string }
  | { status: "unknown"; error: UnknownResultError; label: string }; // may or may not have happened

/**
 * Runs a staff action with a single request_id for its whole lifetime, including automatic
 * retries. A dropped connection or timeout is never reported as failure: it retries a few times
 * on its own, then offers `tryAgain()`, which reuses the same id so a late success and a retry
 * can never both go through.
 *
 * `start(label, ...args)` freezes `args` -- the whole request -- at the moment of the call:
 * every automatic retry and every `tryAgain()` sends exactly that, even if the values the caller
 * would otherwise close over (the doctor picked, the form's contents) change afterward. `label`
 * names the doctor or token the action is about, for error messages; it is frozen the same way.
 * A new `start()` is ignored while the action is pending or its result is still unknown -- call
 * `dismiss()` first. Retrying stops, without reporting anything further, once the component that
 * owns this hook unmounts (the screen closed, or the person signed out).
 */
export function useAction<Args extends unknown[], T>(
  run: (requestId: string, ...args: Args) => Promise<T>,
) {
  const [state, setState] = useState<ActionState<T>>({ status: "idle" });
  const stateRef = useRef(state);
  stateRef.current = state;
  const requestIdRef = useRef<string | null>(null);
  const argsRef = useRef<Args | null>(null);
  const activeRef = useRef(true);

  useEffect(
    () => () => {
      activeRef.current = false;
    },
    [],
  );

  const attempt = useCallback(
    async (requestId: string, attemptNumber: number, args: Args, label: string) => {
      try {
        const result = await run(requestId, ...args);
        if (!activeRef.current) return;
        setState({ status: "done", result, label });
      } catch (error) {
        if (!activeRef.current) return;
        if (error instanceof UnknownResultError) {
          if (attemptNumber < RETRY_DELAYS_MS.length) {
            await new Promise((r) => setTimeout(r, RETRY_DELAYS_MS[attemptNumber]));
            if (!activeRef.current) return;
            await attempt(requestId, attemptNumber + 1, args, label);
            return;
          }
          setState({ status: "unknown", error, label });
        } else if (error instanceof ApiError) {
          setState({ status: "failed", error, label });
        } else {
          throw error;
        }
      }
    },
    [run],
  );

  const start = useCallback(
    (label: string, ...args: Args) => {
      // A pending action, or one whose result is still unknown, must not be started again:
      // dismiss() (or a definite success/failure) is required first.
      if (stateRef.current.status === "pending" || stateRef.current.status === "unknown") return;
      const requestId = newRequestId();
      requestIdRef.current = requestId;
      argsRef.current = args;
      setState({ status: "pending", label });
      void attempt(requestId, 0, args, label);
    },
    [attempt],
  );

  const tryAgain = useCallback(() => {
    if (!requestIdRef.current || !argsRef.current) return;
    const label = stateRef.current.status === "idle" ? "" : stateRef.current.label;
    setState({ status: "pending", label });
    void attempt(requestIdRef.current, 0, argsRef.current, label);
  }, [attempt]);

  const dismiss = useCallback(() => setState({ status: "idle" }), []);

  return {
    state,
    start,
    tryAgain,
    dismiss,
    reset: dismiss,
    isPending: state.status === "pending",
  };
}
