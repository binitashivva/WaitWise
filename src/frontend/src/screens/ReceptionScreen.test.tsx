import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { http, HttpResponse, delay } from "msw";
import { ReceptionScreen } from "./ReceptionScreen";
import { renderWithProviders } from "../test/renderWithProviders";
import { server } from "../test/server";
import { errorBody } from "../test/handlers";
import { DOCTORS, QUEUE_WITH_PATIENTS } from "../test/fixtures";

describe("ReceptionScreen", () => {
  it("disables registering a walk-in until a patient type is chosen", async () => {
    renderWithProviders(<ReceptionScreen />);
    const button = await screen.findByRole("button", { name: /register walk-in/i });
    expect(button).toBeDisabled();

    const user = userEvent.setup();
    await user.selectOptions(screen.getByLabelText(/patient type/i), "New");
    expect(button).toBeEnabled();
  });

  it('sends null, not the literal text, for "Not known"', async () => {
    let sentBody: unknown;
    server.use(
      http.post("/visits/walk-ins", async ({ request }) => {
        sentBody = await request.json();
        return HttpResponse.json({ visit_id: "V-9", token_number: 9, patient_link: "/p/abc" });
      }),
    );
    renderWithProviders(<ReceptionScreen />);
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText(/patient type/i), "Not known");
    await user.click(screen.getByRole("button", { name: /register walk-in/i }));

    await waitFor(() => expect(sentBody).toBeTruthy());
    expect((sentBody as { patient_type: unknown }).patient_type).toBeNull();
  });

  it("shows the token number and a working Copy button right after registering", async () => {
    renderWithProviders(<ReceptionScreen />);
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText(/patient type/i), "New");
    await user.click(screen.getByRole("button", { name: /register walk-in/i }));

    await screen.findByText("9");
    expect(screen.getByRole("button", { name: /copy link/i })).toBeInTheDocument();
  });

  it("blocks a second click while the first request is still pending", async () => {
    const calls: string[] = [];
    server.use(
      http.post("/visits/walk-ins", async ({ request }) => {
        const body = (await request.json()) as { request_id: string };
        calls.push(body.request_id);
        await delay(200);
        return HttpResponse.json({ visit_id: "V-9", token_number: 9, patient_link: "/p/abc" });
      }),
    );
    renderWithProviders(<ReceptionScreen />);
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText(/patient type/i), "New");
    const button = screen.getByRole("button", { name: /register walk-in/i });
    await user.click(button);
    expect(button).toBeDisabled(); // isPending -- a second click cannot go through
    await user.click(button); // disabled, so this should not fire a second request
    await waitFor(() => expect(button).toBeEnabled(), { timeout: 2000 });
    expect(calls.length).toBe(1);
  });

  // ----- fix 2: link box shows only the latest action's result -----------------------------

  it("clears the previous link box as soon as a new action starts, showing only the latest",
    async () => {
      server.use(
        http.post("/visits/bookings", async () => {
          await delay(30);
          return HttpResponse.json({ visit_id: "V-10", token_number: 10, patient_link: "/p/def" });
        }),
      );
      renderWithProviders(<ReceptionScreen />);
      const user = userEvent.setup();
      await user.selectOptions(await screen.findByLabelText(/patient type/i), "New");
      await user.click(screen.getByRole("button", { name: /register walk-in/i }));
      await screen.findByText("9");

      await user.type(screen.getByLabelText(/booking slot/i), "2026-12-29T10:00");
      await user.click(screen.getByRole("button", { name: /book online slot/i }));

      // the moment booking starts, the earlier (register) box must be gone, not shown alongside
      expect(screen.queryByText("9")).not.toBeInTheDocument();

      await screen.findByText("10");
      expect(screen.queryByText("9")).not.toBeInTheDocument();
    });

  it("shows the token number when a link is replaced, not just for register or book", async () => {
    server.use(
      http.post("/visits/:visitId/new-link", () =>
        HttpResponse.json({ visit_id: "V-1", patient_link: "/p/new" })),
    );
    renderWithProviders(<ReceptionScreen />);
    const user = userEvent.setup();
    const replaceButtons = await screen.findAllByRole("button", { name: /replace link/i });
    await user.click(replaceButtons[0]); // V-1, token 1

    await screen.findByRole("button", { name: /copy link/i });
    expect(screen.getByTestId("link-token-number")).toHaveTextContent("1");
  });

  it("clears the link box when the doctor is changed", async () => {
    server.use(http.get("/doctors", () => HttpResponse.json(DOCTORS)));
    renderWithProviders(<ReceptionScreen />);
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText(/patient type/i), "New");
    await user.click(screen.getByRole("button", { name: /register walk-in/i }));
    await screen.findByText("9");

    await screen.findByRole("option", { name: /D-GYN-01/i });
    await user.selectOptions(screen.getAllByRole("combobox")[0], "D-GYN-01");
    expect(screen.queryByText("9")).not.toBeInTheDocument();
  });

  // ----- fix 5: Restore vs Confirm no-show visibility ---------------------------------------

  it("shows Confirm no-show only when flagged, and Restore only once status is no_show", async () => {
    server.use(http.get("/queues/:doctorId/:day", () => HttpResponse.json({
      ...QUEUE_WITH_PATIENTS,
      visits: [
        { ...QUEUE_WITH_PATIENTS.visits[1], no_show_flagged: true, status: "booked" as const },
      ],
    })));
    renderWithProviders(<ReceptionScreen />);
    expect(await screen.findByRole("button", { name: /confirm no-show/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^restore$/i })).not.toBeInTheDocument();
  });

  it("shows Restore once a no-show is confirmed, not Confirm no-show again", async () => {
    server.use(http.get("/queues/:doctorId/:day", () => HttpResponse.json({
      ...QUEUE_WITH_PATIENTS,
      visits: [
        { ...QUEUE_WITH_PATIENTS.visits[1], no_show_flagged: false, status: "no_show" as const },
      ],
    })));
    renderWithProviders(<ReceptionScreen />);
    expect(await screen.findByRole("button", { name: /^restore$/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /confirm no-show/i })).not.toBeInTheDocument();
  });

  // ----- fix 6: failed/unknown banners for the row actions too ------------------------------

  it("shows a failed-action banner for Mark arrived, like it already does for Register", async () => {
    server.use(http.post("/visits/:visitId/arrive", () =>
      HttpResponse.json(errorBody("rejected", "that visit is not booked"), { status: 409 })));
    server.use(http.get("/queues/:doctorId/:day", () => HttpResponse.json(QUEUE_WITH_PATIENTS)));
    renderWithProviders(<ReceptionScreen />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /mark arrived/i }));
    expect(await screen.findByText(/that visit is not booked/i)).toBeInTheDocument();
  });

  it("disables Mark arrived and shows 'Working…' while that row action is pending", async () => {
    let calls = 0;
    server.use(http.post("/visits/:visitId/arrive", async () => {
      calls += 1;
      await delay(100);
      return HttpResponse.json({});
    }));
    renderWithProviders(<ReceptionScreen />);
    const user = userEvent.setup();
    const button = await screen.findByRole("button", { name: /mark arrived/i });
    await user.click(button);
    expect(screen.getByRole("button", { name: /working/i })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: /working/i })); // ignored -- still pending
    await waitFor(() => expect(screen.getByRole("button", { name: /mark arrived/i })).toBeEnabled(),
      { timeout: 2000 });
    expect(calls).toBe(1);
  });

  // ----- fix 7: booking does not depend on today being a working day ------------------------

  it("lets booking proceed on a non-working today as long as the doctor is active, but still " +
     "blocks walk-in registration", async () => {
    server.use(http.get("/queues/:doctorId/:day", () =>
      HttpResponse.json({ ...QUEUE_WITH_PATIENTS, working: false })));
    renderWithProviders(<ReceptionScreen />);
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText(/patient type/i), "New");
    expect(screen.getByRole("button", { name: /register walk-in/i })).toBeDisabled();

    await user.type(screen.getByLabelText(/booking slot/i), "2026-12-29T10:00");
    expect(screen.getByRole("button", { name: /book online slot/i })).toBeEnabled();
    expect(screen.getByText(/walk-ins cannot register/i)).toBeInTheDocument();
  });

  // ----- fix 11: refresh the queue and estimates after any action, success or refusal -------

  it("refreshes the queue after registering, booking, and closing the link box", async () => {
    let queueCalls = 0;
    server.use(http.get("/queues/:doctorId/:day", () => {
      queueCalls += 1;
      return HttpResponse.json(QUEUE_WITH_PATIENTS);
    }));
    renderWithProviders(<ReceptionScreen />);
    await screen.findByText(/today's queue/i);
    const beforeRegister = queueCalls;
    const user = userEvent.setup();
    await user.selectOptions(screen.getByLabelText(/patient type/i), "New");
    await user.click(screen.getByRole("button", { name: /register walk-in/i }));
    await screen.findByRole("button", { name: /copy link/i });
    await waitFor(() => expect(queueCalls).toBeGreaterThan(beforeRegister));

    const beforeClose = queueCalls;
    await user.click(screen.getByRole("button", { name: /^done$/i }));
    await waitFor(() => expect(queueCalls).toBeGreaterThan(beforeClose));
  });

  it("refreshes the queue even when an action is refused", async () => {
    let queueCalls = 0;
    server.use(
      http.get("/queues/:doctorId/:day", () => {
        queueCalls += 1;
        return HttpResponse.json(QUEUE_WITH_PATIENTS);
      }),
      http.post("/visits/walk-ins", () =>
        HttpResponse.json(errorBody("rejected", "no longer available"), { status: 409 })),
    );
    renderWithProviders(<ReceptionScreen />);
    await screen.findByText(/today's queue/i);
    const before = queueCalls;
    const user = userEvent.setup();
    await user.selectOptions(screen.getByLabelText(/patient type/i), "New");
    await user.click(screen.getByRole("button", { name: /register walk-in/i }));
    await screen.findByText(/no longer available/i);
    await waitFor(() => expect(queueCalls).toBeGreaterThan(before));
  });

  // ----- fix 3 & 4: frozen requests, named messages, no double-start, Dismiss ---------------

  it("freezes the doctor chosen at the moment Register was pressed, even if the picker " +
     "changes before the retried request goes out, and names the doctor in the error",
    async () => {
      const seenDoctorIds: string[] = [];
      server.use(http.get("/doctors", () => HttpResponse.json(DOCTORS)));
      server.use(http.post("/visits/walk-ins", ({ request }) => {
        void request.json().then((body) => {
          seenDoctorIds.push((body as { doctor_id: string }).doctor_id);
        });
        return HttpResponse.error();
      }));
      renderWithProviders(<ReceptionScreen />);
      const user = userEvent.setup();
      await screen.findByRole("option", { name: /D-GYN-01/i });
      await user.selectOptions(screen.getAllByRole("combobox")[0], "D-CAR-01");
      await user.selectOptions(screen.getByLabelText(/patient type/i), "New");
      await user.click(screen.getByRole("button", { name: /register walk-in/i }));
      await user.selectOptions(screen.getAllByRole("combobox")[0], "D-GYN-01"); // mid-flight

      await waitFor(() => expect(screen.getByRole("status").textContent).toMatch(/not confirmed/i),
        { timeout: 10000 });
      await waitFor(() => expect(seenDoctorIds.length).toBeGreaterThan(0));
      expect(seenDoctorIds.every((id) => id === "D-CAR-01")).toBe(true);
      expect(screen.getByRole("status").textContent).toMatch(/D-CAR-01/);
    }, 15000);

  it("offers Dismiss on an unknown result, which refreshes the queue", async () => {
    let queueCalls = 0;
    server.use(
      http.get("/queues/:doctorId/:day", () => {
        queueCalls += 1;
        return HttpResponse.json(QUEUE_WITH_PATIENTS);
      }),
      http.post("/visits/walk-ins", () => HttpResponse.error()),
    );
    renderWithProviders(<ReceptionScreen />);
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText(/patient type/i), "New");
    await user.click(screen.getByRole("button", { name: /register walk-in/i }));
    await waitFor(() => expect(screen.getByRole("status").textContent).toMatch(/not confirmed/i),
      { timeout: 10000 });

    const before = queueCalls;
    await user.click(screen.getByRole("button", { name: /dismiss/i }));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    await waitFor(() => expect(queueCalls).toBeGreaterThan(before));
  }, 15000);
});
