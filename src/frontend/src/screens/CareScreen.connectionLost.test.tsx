import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { http, HttpResponse } from "msw";
import { CareScreen } from "./CareScreen";
import { renderWithProviders } from "../test/renderWithProviders";
import { server } from "../test/server";
import { IDENTITY_NURSE } from "../test/fixtures";

// fix 13: while the "Lost connection" banner shows, no action button can be used.
vi.mock("../hooks/useNetworkStatus", () => ({ useConnectionLost: () => true }));

describe("CareScreen while the connection is lost", () => {
  it("disables Report emergency and Mark unavailable", async () => {
    server.use(http.get("/auth/me", () => HttpResponse.json(IDENTITY_NURSE)));
    renderWithProviders(<CareScreen />);
    await screen.findByText(/lost connection/i);

    expect(await screen.findByRole("button", { name: /report emergency/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /mark unavailable/i })).toBeDisabled();
  });
});
