import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { http, HttpResponse, delay } from "msw";
import { ReceptionScreen } from "./ReceptionScreen";
import { renderWithProviders } from "../test/renderWithProviders";
import { server } from "../test/server";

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
});
