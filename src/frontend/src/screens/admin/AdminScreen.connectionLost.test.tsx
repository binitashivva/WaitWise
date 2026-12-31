import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { http, HttpResponse } from "msw";
import { AdminScreen } from "./AdminScreen";
import { renderWithProviders } from "../../test/renderWithProviders";
import { server } from "../../test/server";
import { DOCTORS, IDENTITY_ADMIN } from "../../test/fixtures";

vi.mock("../../hooks/useNetworkStatus", () => ({ useConnectionLost: () => true }));

describe("AdminScreen while the connection is lost", () => {
  it("says so and disables every button that would change something", async () => {
    server.use(
      http.get("/auth/me", () => HttpResponse.json(IDENTITY_ADMIN)),
      http.get("/admin/users", () => HttpResponse.json(
        [{ id: 2, username: "rita", role: "Reception", doctor_id: null, active: true }])),
      http.get("/admin/doctors", () => HttpResponse.json(DOCTORS)),
      http.get("/admin/specialties", () => HttpResponse.json(["Cardiology"])),
    );
    renderWithProviders(<AdminScreen />);
    await screen.findByText(/lost connection/i);
    const row = within(await screen.findByTestId("user-row-rita"));
    for (const name of ["Change role", "Set password", "Deactivate"]) {
      expect(row.getByRole("button", { name })).toBeDisabled();
    }

    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Username"), "nina");
    await user.type(screen.getByLabelText(/^Password/), "a-long-password-1");
    await user.type(screen.getByLabelText("Repeat the password"), "a-long-password-1");
    expect(screen.getByRole("button", { name: "Create account" })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "Doctors" }));
    const doctor = within(await screen.findByTestId("doctor-row-D-CAR-01"));
    expect(doctor.getByRole("button", { name: "Deactivate" })).toBeDisabled();
  });
});
