import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { http, HttpResponse } from "msw";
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
});
