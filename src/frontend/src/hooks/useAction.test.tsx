import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAction } from "./useAction";
import { ApiError, UnknownResultError } from "../api/client";

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

/** Lets pending microtasks (the rejected `run` promise) settle before advancing fake timers. */
async function flushMicrotasks() {
  await act(async () => {
    await Promise.resolve();
  });
}

describe("useAction", () => {
  it("reuses one request_id across the initial call and every retry", async () => {
    const seenIds = new Set<string>();
    const run = vi.fn(async (requestId: string) => {
      seenIds.add(requestId);
      throw new UnknownResultError("dropped");
    });
    const { result } = renderHook(() => useAction(run));

    act(() => result.current.start());
    for (let i = 0; i < 3; i++) {
      await flushMicrotasks();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(4000);
      });
    }
    await flushMicrotasks();

    expect(result.current.state.status).toBe("unknown");
    expect(seenIds.size).toBe(1); // every attempt (initial + retries) used the same id
    expect(run).toHaveBeenCalledTimes(4); // 1 initial + 3 retries
  });

  it("never reports failure for a dropped connection -- only 'unknown', with tryAgain", async () => {
    const run = vi.fn(async () => {
      throw new UnknownResultError("dropped");
    });
    const { result } = renderHook(() => useAction(run));

    act(() => result.current.start());
    for (let i = 0; i < 3; i++) {
      await flushMicrotasks();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(4000);
      });
    }
    await flushMicrotasks();

    expect(result.current.state.status).toBe("unknown");
    expect(result.current.state.status).not.toBe("failed");
  });

  it("surfaces a definite ApiError as 'failed' with no retry", async () => {
    const error = new ApiError(409, "conflict", "already taken");
    const run = vi.fn(async () => {
      throw error;
    });
    const { result } = renderHook(() => useAction(run));

    act(() => result.current.start());
    await flushMicrotasks();

    expect(result.current.state.status).toBe("failed");
    expect(run).toHaveBeenCalledTimes(1); // no retry on a definite failure
  });

  it("tryAgain reuses the same request_id and args as the original call", async () => {
    vi.useRealTimers(); // simpler to let the (short) success path run on real timers
    const seenIds: string[] = [];
    let shouldFail = true;
    const run = vi.fn(async (requestId: string, visitId: string) => {
      seenIds.push(requestId);
      if (shouldFail) throw new UnknownResultError("dropped");
      return { visitId };
    });
    const { result } = renderHook(() => useAction(run));

    await act(async () => {
      result.current.start("V-1");
    });
    await waitFor(() => expect(result.current.state.status).toBe("unknown"), { timeout: 15000 });

    shouldFail = false;
    await act(async () => {
      result.current.tryAgain();
    });
    await waitFor(() => expect(result.current.state.status).toBe("done"));

    expect(new Set(seenIds).size).toBe(1); // tryAgain did not mint a new id
    expect(run.mock.calls.every((call) => call[1] === "V-1")).toBe(true);
  }, 20000);
});
