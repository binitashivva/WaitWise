import { useEffect, useRef } from "react";
import { Banner } from "../../components/Banner";
import type { useAction } from "../../hooks/useAction";

type Action = Pick<ReturnType<typeof useAction<never[], unknown>>, "state" | "tryAgain" | "dismiss">;

/** What became of the last admin action. `retryable`: it carries a request_id, so sending it
 * again is safe. Without one it is never sent again: the admin checks the list and decides. */
export function ActionOutcome({
  action,
  retryable = false,
  check = "the list",
}: {
  action: Action;
  retryable?: boolean;
  check?: string;
}) {
  const { state } = action;
  if (state.status === "done") return <Banner kind="info">{state.label}: saved.</Banner>;
  if (state.status === "failed") {
    return <Banner kind="error">{state.label}: {state.error.message}</Banner>;
  }
  if (state.status !== "unknown") return null;
  return (
    <Banner kind="warning">
      {state.label}:{" "}
      {retryable
        ? "not confirmed yet — the connection dropped. "
        : `Not confirmed. Check ${check} before trying again. `}
      {retryable && (
        <>
          <button type="button" onClick={action.tryAgain}>
            Try again
          </button>{" "}
        </>
      )}
      <button type="button" onClick={action.dismiss}>
        {retryable ? `Dismiss (check ${check} first)` : "OK"}
      </button>
    </Banner>
  );
}

/** Reloads after any answer, or the lack of one, so the screen shows what the server has. */
export function useReloadAfter(status: string, reload: () => void) {
  const previous = useRef(status);
  useEffect(() => {
    const dismissedUnknown = previous.current === "unknown" && status === "idle";
    previous.current = status;
    if (status === "done" || status === "failed" || status === "unknown" || dismissedUnknown) {
      reload();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status]);
}

export interface TabProps {
  active: boolean;
  connectionLost: boolean;
}
