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
 * A new `start()` is ignored (and returns false) while the action is pending or its result is
 * still unknown -- call `dismiss()` first. An answer to a dismissed or older request is dropped.
 * Retrying stops, without reporting anything further, once the component that owns this hook
 * unmounts (the screen closed, or the person signed out).
 *
 * `{ retry: false }` is for requests the server cannot recognise when repeated (no request_id):
 * they are sent once, never again, and `args` (which may hold a password) are not kept. A lost
 * answer is "unknown" at once, `tryAgain` does nothing, and only `dismiss()` allows a new start.
 */
export function useAction<Args extends unknown[], T>(
  run: (requestId: string, ...args: Args) => Promise<T>,
  { retry = true }: { retry?: boolean } = {},
) {
  const [state, setState] = useState<ActionState<T>>({ status: "idle" });
  const stateRef = useRef(state); // updated at once, so two presses before a render see it
  const generationRef = useRef(0);
  const requestIdRef = useRef<string | null>(null);
  const argsRef = useRef<Args | null>(null);
  const activeRef = useRef(true);

  useEffect(() => {
    activeRef.current = true; // StrictMode runs the cleanup once and then the effect again
    return () => {
      activeRef.current = false;
    };
  }, []);

  const update = useCallback((next: ActionState<T>) => {
    stateRef.current = next;
    setState(next);
  }, []);

  const attempt = useCallback(
    async (requestId: string, args: Args, label: string) => {
      const generation = ++generationRef.current;
      const stale = () => !activeRef.current || generation !== generationRef.current;
      for (let attemptNumber = 0; ; attemptNumber++) {
        try {
          const result = await run(requestId, ...args);
          if (!stale()) update({ status: "done", result, label });
          return;
        } catch (error) {
          if (stale()) return;
          if (error instanceof ApiError) {
            update({ status: "failed", error, label });
            return;
          }
          if (!(error instanceof UnknownResultError)) throw error;
          if (!retry || attemptNumber >= RETRY_DELAYS_MS.length) {
            update({ status: "unknown", error, label });
            return;
          }
          await new Promise((r) => setTimeout(r, RETRY_DELAYS_MS[attemptNumber]));
          if (stale()) return;
        }
      }
    },
    [run, update, retry],
  );

  const start = useCallback(
    (label: string, ...args: Args): boolean => {
      // A pending action, or one whose result is still unknown, must not be started again:
      // dismiss() (or a definite success/failure) is required first.
      const { status } = stateRef.current;
      if (status === "pending" || status === "unknown") return false;
      const requestId = newRequestId();
      requestIdRef.current = requestId;
      argsRef.current = retry ? args : null;
      update({ status: "pending", label });
      void attempt(requestId, args, label);
      return true;
    },
    [attempt, update, retry],
  );

  const tryAgain = useCallback(() => {
    const current = stateRef.current;
    if (current.status !== "unknown" || !requestIdRef.current || !argsRef.current) return;
    update({ status: "pending", label: current.label });
    void attempt(requestIdRef.current, argsRef.current, current.label);
  }, [attempt, update]);

  const dismiss = useCallback(() => {
    generationRef.current++;
    update({ status: "idle" });
  }, [update]);

  return {
    state,
    start,
    tryAgain,
    dismiss,
    reset: dismiss,
    isPending: state.status === "pending",
  };
}
