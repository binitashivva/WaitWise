import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { http, HttpResponse, delay } from "msw";
import { CareScreen } from "./CareScreen";
import { renderWithProviders } from "../test/renderWithProviders";
import { server } from "../test/server";
import { EMPTY_QUEUE, IDENTITY_NURSE } from "../test/fixtures";

function asNurse() {
  server.use(http.get("/auth/me", () => HttpResponse.json(IDENTITY_NURSE)));
}

const TWO_WAITING = {
  ...EMPTY_QUEUE,
  next_visit_id: "V-1",
  visits: [
    { visit_id: "V-1", token_number: 1, patient_type: "New", appointment_type: "Walk-in" as const,
      booked_time: null, arrived_at: "2026-12-29T09:00:00", status: "waiting" as const,
      no_show_flagged: false, patients_ahead: 0 },
    { visit_id: "V-2", token_number: 2, patient_type: "New", appointment_type: "Walk-in" as const,
      booked_time: null, arrived_at: "2026-12-29T09:05:00", status: "waiting" as const,
      no_show_flagged: false, patients_ahead: 1 },
  ],
};

const IN_CONSULTATION = {
  ...EMPTY_QUEUE,
  current_visit_id: "V-1",
  next_visit_id: null,
  emergencies_pending: 1,
  visits: [
    { visit_id: "V-1", token_number: 1, patient_type: "New", appointment_type: "Walk-in" as const,
      booked_time: null, arrived_at: "2026-12-29T09:00:00", status: "in_consultation" as const,
      no_show_flagged: false, patients_ahead: 0 },
  ],
};

describe("CareScreen", () => {
  it("asks for confirmation before calling the next patient", async () => {
    asNurse();
    let called = false;
    server.use(http.post("/queues/:doctorId/call-next", () => {
      called = true;
      return HttpResponse.json({});
    }));
    renderWithProviders(<CareScreen />);

    const user = userEvent.setup();
    const callButton = await screen.findByRole("button", { name: /call next/i });
    await user.click(callButton);

    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(called).toBe(false); // not yet confirmed

    await user.click(screen.getByRole("button", { name: /^call$/i }));
    await waitFor(() => expect(called).toBe(true));
  });

  it("requires a non-empty reason before allowing an out-of-order call", async () => {
    asNurse();
    server.use(http.get("/queues/:doctorId/:day", () => HttpResponse.json(TWO_WAITING)));
    renderWithProviders(<CareScreen />);
    const user = userEvent.setup();

    const outOfOrderButton = await screen.findByRole("button", { name: /call out of order/i });
    await user.click(outOfOrderButton);

    const callButton = screen.getByRole("button", { name: /^call$/i });
    expect(callButton).toBeDisabled();

    await user.type(screen.getByPlaceholderText(/required/i), "doctor's request");
    expect(callButton).toBeEnabled();
  });

  it("hides the doctor picker and shows the specialization for a Doctor-role user", async () => {
    server.use(
      http.get("/auth/me", () =>
        HttpResponse.json({
          username: "test-doctor",
          role: "Doctor",
          doctor_id: "D-CAR-01",
          csrf_token: "csrf",
          today: "2026-12-29",
        }),
      ),
      http.get("/doctors", () =>
        HttpResponse.json([{ doctor_id: "D-CAR-01", specialization: "Cardiology", active: true }]),
      ),
    );
    renderWithProviders(<CareScreen />);
    await screen.findByText(/D-CAR-01/);
    expect(screen.getByText(/Cardiology/)).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  });

  // ----- fix 1: real doctor_status values, not "away" ---------------------------------------

  it("shows 'Mark available' only once the status is 'Unavailable', never for any other status",
    async () => {
      asNurse();
      server.use(http.get("/queues/:doctorId/:day", () =>
        HttpResponse.json({ ...EMPTY_QUEUE, doctor_status: "Unavailable" })));
      renderWithProviders(<CareScreen />);
      expect(await screen.findByRole("button", { name: /mark available/i })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /mark unavailable/i })).not.toBeInTheDocument();
    });

  it("hides the call and start-emergency controls while the doctor is off shift", async () => {
    asNurse();
    server.use(http.get("/queues/:doctorId/:day", () =>
      HttpResponse.json({ ...TWO_WAITING, doctor_status: "Off shift", emergencies_pending: 1 })));
    renderWithProviders(<CareScreen />);
    await screen.findByText(/Doctor: Off shift/);
    expect(screen.queryByRole("button", { name: /^call next/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^start emergency$/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/finish the current consultation first/i)).not.toBeInTheDocument();
  });

  // ----- fix 8: dialog wording -------------------------------------------------------------

  it("says nobody can be called in, not that walk-ins or bookings stop, when marking unavailable",
    async () => {
      asNurse();
      renderWithProviders(<CareScreen />);
      const user = userEvent.setup();
      await user.click(await screen.findByRole("button", { name: /mark unavailable/i }));
      expect(screen.getByText(/nobody can be called in/i)).toBeInTheDocument();
      expect(screen.queryByText(/walk-ins or bookings/i)).not.toBeInTheDocument();
    });

  it("offers a hint instead of a Start emergency button while a consultation is running",
    async () => {
      asNurse();
      server.use(http.get("/queues/:doctorId/:day", () => HttpResponse.json(IN_CONSULTATION)));
      renderWithProviders(<CareScreen />);
      await screen.findByText("1 emergency waiting");
      expect(screen.queryByRole("button", { name: /^start emergency$/i })).not.toBeInTheDocument();
      expect(screen.getByText(/finish the current consultation first/i)).toBeInTheDocument();
    });

  it("does not mention pausing the current consultation when confirming to start an emergency",
    async () => {
      asNurse();
      server.use(http.get("/queues/:doctorId/:day", () =>
        HttpResponse.json({ ...EMPTY_QUEUE, emergencies_pending: 1 })));
      renderWithProviders(<CareScreen />);
      const user = userEvent.setup();
      await user.click(await screen.findByRole("button", { name: /^start emergency$/i }));
      expect(screen.queryByText(/pause/i)).not.toBeInTheDocument();
    });

  // ----- fix 14: wording ---------------------------------------------------------------------

  it("uses the singular wording for exactly one pending emergency", async () => {
    asNurse();
    server.use(http.get("/queues/:doctorId/:day", () =>
      HttpResponse.json({ ...EMPTY_QUEUE, emergencies_pending: 1 })));
    renderWithProviders(<CareScreen />);
    expect(await screen.findByText("1 emergency waiting")).toBeInTheDocument();
  });

  it("uses the plural wording for more than one pending emergency", async () => {
    asNurse();
    server.use(http.get("/queues/:doctorId/:day", () =>
      HttpResponse.json({ ...EMPTY_QUEUE, emergencies_pending: 2 })));
    renderWithProviders(<CareScreen />);
    expect(await screen.findByText("2 emergencies waiting")).toBeInTheDocument();
  });

  it("shows 'Next: emergency first' when an emergency is waiting", async () => {
    asNurse();
    server.use(http.get("/queues/:doctorId/:day", () =>
      HttpResponse.json({ ...EMPTY_QUEUE, emergencies_pending: 1 })));
    renderWithProviders(<CareScreen />);
    expect(await screen.findByText("Next: emergency first")).toBeInTheDocument();
  });

  it("shows 'Next: decided after this consultation' while one is running", async () => {
    asNurse();
    server.use(http.get("/queues/:doctorId/:day", () => HttpResponse.json({
      ...EMPTY_QUEUE, current_visit_id: "V-1",
      visits: [{ visit_id: "V-1", token_number: 1, patient_type: "New",
        appointment_type: "Walk-in" as const, booked_time: null,
        arrived_at: "2026-12-29T09:00:00", status: "in_consultation" as const,
        no_show_flagged: false, patients_ahead: 0 }],
    })));
    renderWithProviders(<CareScreen />);
    expect(await screen.findByText("Next: decided after this consultation")).toBeInTheDocument();
  });

  // ----- fix 3 & 4: frozen requests, named messages, no double-start -------------------------

  it("freezes the doctor for Report emergency and names it in the error, even if the doctor " +
     "picker changes before the retried request is sent", async () => {
    const seenDoctorIds: string[] = [];
    server.use(http.get("/doctors", () => HttpResponse.json([
      { doctor_id: "D-CAR-01", specialization: "Cardiology", active: true },
      { doctor_id: "D-GYN-01", specialization: "Gynecology", active: true },
    ])));
    server.use(http.post("/queues/:doctorId/emergencies/report", ({ params }) => {
      seenDoctorIds.push(params.doctorId as string);
      return HttpResponse.error();
    }));
    asNurse();
    renderWithProviders(<CareScreen />);
    const user = userEvent.setup();

    await screen.findByRole("option", { name: /D-GYN-01/i });
    await user.selectOptions(screen.getByRole("combobox"), "D-CAR-01");
    await user.click(screen.getByRole("button", { name: /report emergency/i }));
    await user.selectOptions(screen.getByRole("combobox"), "D-GYN-01"); // changed mid-flight

    await waitFor(() => expect(screen.getByText(/not confirmed yet/i)).toBeInTheDocument(),
      { timeout: 10000 });
    expect(seenDoctorIds.every((id) => id === "D-CAR-01")).toBe(true);
    expect(screen.getByRole("status").textContent).toMatch(/D-CAR-01/);
  }, 15000);

  it("ignores a second click on Report emergency while the first is still pending", async () => {
    let calls = 0;
    server.use(http.post("/queues/:doctorId/emergencies/report", async () => {
      calls += 1;
      await delay(100);
      return HttpResponse.json({});
    }));
    asNurse();
    renderWithProviders(<CareScreen />);
    const user = userEvent.setup();

    const button = await screen.findByRole("button", { name: /report emergency/i });
    await user.click(button);
    expect(screen.getByText(/working/i)).toBeInTheDocument();
    await user.click(button); // disabled -- should not fire a second request
    await waitFor(() => expect(button).toBeEnabled(), { timeout: 2000 });
    expect(calls).toBe(1);
  });

  it("still offers the call and emergency buttons for an inactive doctor", async () => {
    asNurse();
    server.use(http.get("/queues/:doctorId/:day", () =>
      HttpResponse.json({ ...TWO_WAITING, doctor_active: false, emergencies_pending: 1 })));
    renderWithProviders(<CareScreen />);
    expect(await screen.findByRole("button", { name: /^call next/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^start emergency$/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /call out of order/i })).toBeInTheDocument();
  });

  it("says patients can be called in again when marking a doctor available", async () => {
    asNurse();
    server.use(http.get("/queues/:doctorId/:day", () =>
      HttpResponse.json({ ...EMPTY_QUEUE, doctor_status: "Unavailable" })));
    renderWithProviders(<CareScreen />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /mark available/i }));
    expect(screen.getByText("Patients can be called in again.")).toBeInTheDocument();
  });

  // ----- Phase 4B: why nobody is next ---------------------------------------------------------

  const waitingEarly = {
    visit_id: "V-5", token_number: 5, patient_type: "New", appointment_type: "Online" as const,
    booked_time: "2026-12-29T10:30:00", arrived_at: "2026-12-29T09:00:00",
    status: "waiting" as const, no_show_flagged: false, patients_ahead: 0,
  };

  it.each([
    [{ doctor_status: "Unavailable" }, "Nobody can be called: the doctor is unavailable."],
    [{ doctor_status: "Off shift" }, "Nobody can be called: the shift has not started yet."],
    [{ doctor_status: "Break", visits: [waitingEarly] },
      "The doctor is on a break. Nobody is next until it ends."],
    [{ visits: [waitingEarly], next_due: { visit_id: "V-5", token_number: 5,
      booked_time: "2026-12-29T10:30:00" } },
      "Nobody is due yet: token 5 is booked for 10:30."],
    [{}, "Nobody is waiting."],
  ])("explains why nobody is next: %j", async (changes, message) => {
    asNurse();
    server.use(http.get("/queues/:doctorId/:day", () =>
      HttpResponse.json({ ...EMPTY_QUEUE, ...changes })));
    renderWithProviders(<CareScreen />);
    expect(await screen.findByText(message)).toBeInTheDocument();
  });

  it("still offers Call out of order during a break", async () => {
    asNurse();
    server.use(http.get("/queues/:doctorId/:day", () =>
      HttpResponse.json({ ...EMPTY_QUEUE, doctor_status: "Break", visits: [waitingEarly] })));
    renderWithProviders(<CareScreen />);
    expect(await screen.findByRole("button", { name: /call out of order/i })).toBeInTheDocument();
  });
});

describe("CareScreen during an emergency", () => {
  it.each([
    ["patients waiting", { visits: TWO_WAITING.visits }],
    ["nobody waiting", { visits: [] }],
    ["another emergency pending", { visits: [], emergencies_pending: 1 }],
  ])("says the doctor is with an emergency, with %s", async (_name, extra) => {
    asNurse();
    server.use(http.get("/queues/:doctorId/:day", () => HttpResponse.json({
      ...EMPTY_QUEUE, on_emergency: true, doctor_status: "Emergency", ...extra,
    })));
    renderWithProviders(<CareScreen />);

    expect(await screen.findByText("The doctor is with an emergency.")).toBeInTheDocument();
    expect(screen.queryByText(/not decided yet|nobody is waiting/i)).not.toBeInTheDocument();
  });
});
