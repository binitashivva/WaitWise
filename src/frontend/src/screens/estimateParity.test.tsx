import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { http, HttpResponse } from "msw";
import { ReceptionScreen } from "./ReceptionScreen";
import { CareScreen } from "./CareScreen";
import { renderWithProviders } from "../test/renderWithProviders";
import { server } from "../test/server";
import { IDENTITY_NURSE, PREDICTIONS_WITH_ROW, QUEUE_WITH_PATIENTS } from "../test/fixtures";

/**
 * Regression test for the bug where Reception showed a bare dash for a waiting
 * patient's estimate while Nurse and Doctor showed the real range, because
 * ReceptionScreen never fetched predictions at all.
 */
describe("estimate parity across roles", () => {
  it("shows the same estimated start range on Reception as on Nurse, for the same patient", async () => {
    server.use(
      http.get("/queues/:doctorId/:day", () => HttpResponse.json(QUEUE_WITH_PATIENTS)),
      http.get("/predictions/:doctorId/:day", () => HttpResponse.json(PREDICTIONS_WITH_ROW)),
    );

    const { unmount } = renderWithProviders(<ReceptionScreen />);
    const receptionRange = await screen.findByText("09:45–10:05");
    expect(receptionRange).toBeInTheDocument();
    unmount();

    server.use(http.get("/auth/me", () => HttpResponse.json(IDENTITY_NURSE)));
    renderWithProviders(<CareScreen />);
    const nurseRange = await screen.findByText("09:45–10:05");
    expect(nurseRange).toBeInTheDocument();
  });
});
