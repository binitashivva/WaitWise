import { act, renderHook, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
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

    act(() => result.current.start("D-CAR-01"));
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

  it("keeps the request frozen at the moment of the first press, even if the caller's own\n" +
     "   values would be different by the time a retry runs", async () => {
    const seenArgs: string[] = [];
    const run = vi.fn(async (_requestId: string, doctorId: string) => {
      seenArgs.push(doctorId);
      throw new UnknownResultError("dropped");
    });
    const { result } = renderHook(() => useAction(run));

    act(() => result.current.start("D-CAR-01", "D-CAR-01"));
    for (let i = 0; i < 3; i++) {
      await flushMicrotasks();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(4000);
      });
    }
    await flushMicrotasks();

    expect(seenArgs.every((doctorId) => doctorId === "D-CAR-01")).toBe(true);
    if (result.current.state.status !== "idle") {
      expect(result.current.state.label).toBe("D-CAR-01");
    } else {
      throw new Error("expected a non-idle state");
    }
  });

  it("ignores a new start while the same action is still pending", async () => {
    vi.useRealTimers();
    let calls = 0;
    const run = vi.fn(async () => {
      calls += 1;
      await new Promise((r) => setTimeout(r, 50));
      return "ok";
    });
    const { result } = renderHook(() => useAction(run));

    act(() => result.current.start("D-CAR-01"));
    act(() => result.current.start("D-CAR-01")); // ignored -- the first is still pending
    await waitFor(() => expect(result.current.state.status).toBe("done"));

    expect(calls).toBe(1);
    vi.useFakeTimers();
  });

  it("ignores a new start while the result of the last attempt is still unknown", async () => {
    const run = vi.fn(async () => {
      throw new UnknownResultError("dropped");
    });
    const { result } = renderHook(() => useAction(run));

    act(() => result.current.start("D-CAR-01"));
    for (let i = 0; i < 3; i++) {
      await flushMicrotasks();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(4000);
      });
    }
    await flushMicrotasks();
    expect(result.current.state.status).toBe("unknown");

    act(() => result.current.start("D-CAR-01")); // ignored -- still unknown, not idle
    await flushMicrotasks();
    expect(result.current.state.status).toBe("unknown");
    expect(run).toHaveBeenCalledTimes(4); // no extra call from the ignored start
  });

  it("dismiss clears an unknown result back to idle, allowing a fresh start", async () => {
    const run = vi.fn(async () => {
      throw new UnknownResultError("dropped");
    });
    const { result } = renderHook(() => useAction(run));

    act(() => result.current.start("D-CAR-01"));
    for (let i = 0; i < 3; i++) {
      await flushMicrotasks();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(4000);
      });
    }
    await flushMicrotasks();
    expect(result.current.state.status).toBe("unknown");

    act(() => result.current.dismiss());
    expect(result.current.state.status).toBe("idle");
  });

  it("never reports failure for a dropped connection -- only 'unknown', with tryAgain", async () => {
    const run = vi.fn(async () => {
      throw new UnknownResultError("dropped");
    });
    const { result } = renderHook(() => useAction(run));

    act(() => result.current.start("D-CAR-01"));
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

    act(() => result.current.start("D-CAR-01"));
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
      result.current.start("token 1", "V-1");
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

  it("finishes an action inside StrictMode, which runs effects twice", async () => {
    const run = vi.fn(async () => "ok");
    const { result } = renderHook(() => useAction(run), { wrapper: StrictMode });

    act(() => void result.current.start("D-CAR-01"));
    await flushMicrotasks();

    expect(result.current.state.status).toBe("done");
  });

  it("never lets the answer to an older request overwrite a newer one", async () => {
    const answers: ((value: string) => void)[] = [];
    const run = vi.fn(() => new Promise<string>((resolve) => answers.push(resolve)));
    const { result } = renderHook(() => useAction(run));

    act(() => void result.current.start("first"));
    act(() => result.current.reset());
    act(() => void result.current.start("second"));
    await act(async () => answers[1]("second answer"));
    await act(async () => answers[0]("first answer")); // arrives late

    expect(result.current.state).toMatchObject({ status: "done", result: "second answer" });
  });
});

describe("useAction without a request id on the server", () => {
  it("sends once, never again, and waits for dismiss()", async () => {
    const run = vi.fn(async () => {
      throw new UnknownResultError("dropped");
    });
    const { result } = renderHook(() => useAction(run, { retry: false }));

    act(() => void result.current.start("New account x"));
    await flushMicrotasks();
    expect(result.current.state.status).toBe("unknown");
    await act(async () => void (await vi.advanceTimersByTimeAsync(20_000)));
    act(() => result.current.tryAgain());
    expect(result.current.start("again")).toBe(false);
    expect(run).toHaveBeenCalledTimes(1);

    act(() => result.current.dismiss());
    expect(result.current.state.status).toBe("idle");
  });
});
