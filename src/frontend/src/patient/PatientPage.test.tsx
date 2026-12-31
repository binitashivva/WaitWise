import { act, fireEvent, render, screen } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PatientPage } from "./PatientPage";
import { codeFromPath, type PatientVisit } from "./api";

const CODE = "Secret-code_123";
const WAITING: PatientVisit = {
  token_number: 7,
  status: "waiting",
  booked_time: null,
  waiting_range: { from: "10:35", to: "13:05" },
  patients_ahead: 3,
  last_updated: "2026-12-28T10:02:41.123456",
  rough_estimate: false,
};

const fetchMock = vi.fn<typeof fetch>();
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const answer = (changes: Partial<PatientVisit> = {}) =>
  fetchMock.mockImplementation(async () => json({ ...WAITING, ...changes }));
const offline = () => fetchMock.mockImplementation(async () => {
  throw new TypeError("network");
});

/** Lets pending answers arrive and moves the timers on. */
const wait = (ms = 0) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
async function open() {
  render(<PatientPage code={CODE} />);
  await wait();
}
const text = () => document.body.textContent ?? "";

beforeEach(() => {
  vi.useFakeTimers({
    toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date", "performance"],
  });
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("PatientPage", () => {
  it("shows the range, the number ahead and when the estimate was made", async () => {
    answer();
    await open();
    expect(screen.getByText("10:35 am – 1:05 pm")).toBeInTheDocument();
    expect(text()).toContain("This is an estimate and can change.");
    expect(text()).toContain("Patients ahead: 3");
    expect(text()).toContain("Estimate last updated: Mon 28 Dec 2026, 10:02 am");
    expect(text()).not.toContain("Rough estimate");
  });

  it("labels a rough estimate", async () => {
    answer({ rough_estimate: true });
    await open();
    expect(text()).toContain("Rough estimate");
  });

  it("says no estimate is available when there is no range", async () => {
    answer({ waiting_range: null, last_updated: null });
    await open();
    expect(text()).toContain("No estimate is available right now.");
    expect(text()).not.toContain("Estimated start");
    expect(text()).not.toContain("last updated");
  });

  it.each([
    ["booked", "You will see an estimated time after you arrive. If your booked time has passed, " +
      "please speak to reception."],
    ["in_consultation", "Your consultation is in progress."],
    ["seen", "Your visit is complete. Thank you."],
    ["cancelled", "This visit has been cancelled. Please speak to reception."],
    ["no_show", "You are marked as not arrived. Please speak to reception."],
  ] as const)("has its own message for %s, without an estimate", async (status, message) => {
    answer({ status, booked_time: "2026-12-28T11:00:00" });
    await open();
    expect(text()).toContain(message);
    expect(text()).toContain("Booked: Mon 28 Dec 2026, 11:00 am");
    expect(text()).not.toContain("Estimated start");
    expect(text()).not.toContain("last updated");
  });

  it("asks without cookies and keeps the code out of the title, storage and console", async () => {
    const spies = (["log", "warn", "error", "info", "debug"] as const).map((level) =>
      vi.spyOn(console, level));
    answer();
    await open();
    expect(fetchMock.mock.calls[0][0]).toBe(`/p/${CODE}`);
    expect(fetchMock.mock.calls[0][1]?.credentials).toBe("omit");
    offline();
    await wait(60_000);
    expect(text()).not.toContain(CODE);
    expect(document.title).not.toContain(CODE);
    expect(JSON.stringify([localStorage, sessionStorage])).not.toContain(CODE);
    expect(spies.flatMap((spy) => spy.mock.calls).join()).not.toContain(CODE);
    spies.forEach((spy) => spy.mockRestore());
  });

  it("says a 404 link is not valid, clears everything and stops asking", async () => {
    answer();
    await open();
    fetchMock.mockImplementation(async () => json({ error: { code: "link_not_valid" } }, 404));
    await wait(60_000);
    expect(text()).toContain("This link is not valid.");
    expect(text()).not.toContain("Your token");
    const calls = fetchMock.mock.calls.length;
    await wait(5 * 60_000);
    expect(fetchMock.mock.calls.length).toBe(calls);
  });

  it("does not ask at all for an address that is not a link", async () => {
    render(<PatientPage code={codeFromPath("/patient/not a code")} />);
    await wait();
    expect(text()).toContain("This link is not valid.");
    expect(fetchMock).not.toHaveBeenCalled();
    expect(codeFromPath(`/patient/${CODE}`)).toBe(CODE);
  });

  it("reads the code with a slash at the end, and nothing else under /patient/", () => {
    expect(codeFromPath(`/patient/${CODE}/`)).toBe(CODE);
    for (const path of ["/patient/", "/patient/a/b", `/patient/${CODE}//`]) {
      expect(codeFromPath(path)).toBeNull();
    }
  });

  it.each([
    ["a network error", offline],
    ["a 503", () => fetchMock.mockImplementation(async () => json({}, 503))],
  ])("keeps only the token and booked time after %s", async (_name, fail) => {
    answer({ booked_time: "2026-12-28T11:00:00" });
    await open();
    fail();
    await wait(60_000);
    expect(text()).toContain("We cannot connect right now.");
    expect(text()).toContain("Your token 7");
    expect(text()).toContain("Booked:");
    for (const gone of ["10:35", "Patients ahead", "You are in the queue", "last updated"]) {
      expect(text()).not.toContain(gone);
    }
  });

  it("sends one request for a double click on Try again, and recovers", async () => {
    offline();
    await open();
    let finish: (response: Response) => void = () => {};
    fetchMock.mockReset();
    fetchMock.mockImplementation(() => new Promise((resolve) => (finish = resolve)));
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await act(async () => finish(json(WAITING)));
    expect(text()).toContain("10:35 am");
  });

  it.each([
    ["the phone slept (only its wall clock moved)", () => vi.setSystemTime(Date.now() + 130_000)],
    ["no new answer arrived and the phone's time was set back", () => {
      vi.advanceTimersByTime(130_000);
      vi.setSystemTime(Date.now() - 3_600_000);
    }],
  ])("hides a range more than two minutes old when %s", async (_name, pass) => {
    answer();
    await open();
    fetchMock.mockImplementation(() => new Promise(() => {})); // nothing answers any more
    act(() => void pass());
    act(() => void document.dispatchEvent(new Event("visibilitychange")));
    expect(text()).not.toContain("10:35");
    expect(text()).toContain("Checking your visit");
  });

  it("asks again when the page is opened again, and drops the older request's answer",
    async () => {
      const answers: ((response: Response) => void)[] = [];
      fetchMock.mockImplementation(() => new Promise((resolve) => answers.push(resolve)));
      await open();
      act(() => void document.dispatchEvent(new Event("visibilitychange")));
      expect(answers).toHaveLength(2);
      await act(async () => answers[1](json({ ...WAITING, status: "seen" })));
      await act(async () => answers[0](json(WAITING))); // the older one arrives late
      expect(text()).toContain("Your visit is complete.");
    });

  it("works inside StrictMode", async () => {
    answer();
    render(<StrictMode><PatientPage code={CODE} /></StrictMode>);
    await wait();
    expect(text()).toContain("10:35 am");
  });
});
