import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ReceptionScreen } from "./ReceptionScreen";
import { renderWithProviders } from "../test/renderWithProviders";

// fix 13: while the "Lost connection" banner shows, no action button can be used.
vi.mock("../hooks/useNetworkStatus", () => ({ useConnectionLost: () => true }));

describe("ReceptionScreen while the connection is lost", () => {
  it("disables Register, Book and the row action buttons", async () => {
    renderWithProviders(<ReceptionScreen />);
    await screen.findByText(/lost connection/i);

    const user = userEvent.setup();
    await user.selectOptions(screen.getByLabelText(/patient type/i), "New");
    expect(screen.getByRole("button", { name: /register walk-in/i })).toBeDisabled();

    await user.type(screen.getByLabelText(/booking slot/i), "2026-12-29T10:00");
    expect(screen.getByRole("button", { name: /book online slot/i })).toBeDisabled();

    expect((await screen.findAllByRole("button", { name: /replace link/i }))[0]).toBeDisabled();
  });
});
