import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { http, HttpResponse } from "msw";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { App } from "./App";
import { SESSION_EXPIRED_EVENT } from "./api/queryClient";
import { errorBody } from "./test/handlers";
import { server } from "./test/server";
import { DOCTORS, IDENTITY_ADMIN, IDENTITY_DOCTOR, IDENTITY_NURSE, IDENTITY_RECEPTION } from "./test/fixtures";

function signedInAsReception() {
  server.use(
    http.get("/auth/me", () => HttpResponse.json(IDENTITY_RECEPTION)),
    http.get("/doctors", () => HttpResponse.json(DOCTORS)),
  );
}

function renderApp() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>,
  );
}

async function signIn(username: string) {
  const user = userEvent.setup();
  await screen.findByLabelText(/username/i);
  await user.type(screen.getByLabelText(/username/i), username);
  await user.type(screen.getByLabelText(/password/i), "whatever-12345");
  await user.click(screen.getByRole("button", { name: /sign in/i }));
}

describe("App role-based routing", () => {
  it("shows the login page when signed out, then the Reception screen for a Reception login", async () => {
    server.use(http.get("/auth/me", () => new HttpResponse(null, { status: 401 })));
    renderApp();

    await screen.findByText(/staff sign-in/i);

    server.use(http.post("/auth/login", () => HttpResponse.json(IDENTITY_RECEPTION)));
    await signIn("test-reception");

    await waitFor(() => expect(screen.getByRole("heading", { name: "Reception" })).toBeInTheDocument());
  });

  it("routes a Nurse login to the shared Care screen", async () => {
    server.use(
      http.get("/auth/me", () => new HttpResponse(null, { status: 401 })),
      http.post("/auth/login", () => HttpResponse.json(IDENTITY_NURSE)),
      http.get("/doctors", () => HttpResponse.json(DOCTORS)),
    );
    renderApp();
    await screen.findByText(/staff sign-in/i);
    await signIn("test-nurse");
    await waitFor(() => expect(screen.getByRole("heading", { name: "Nurse" })).toBeInTheDocument());
  });

  it("routes a Doctor login to the shared Care screen, scoped to their own doctor_id", async () => {
    server.use(
      http.get("/auth/me", () => new HttpResponse(null, { status: 401 })),
      http.post("/auth/login", () => HttpResponse.json(IDENTITY_DOCTOR)),
      http.get("/doctors", () => HttpResponse.json([DOCTORS[0]])),
    );
    renderApp();
    await screen.findByText(/staff sign-in/i);
    await signIn("test-doctor");
    await waitFor(() =>
      expect(screen.getByRole("heading", { level: 1, name: "Doctor" })).toBeInTheDocument(),
    );
    expect(screen.getByText(/D-CAR-01/)).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument(); // no doctor picker for a Doctor
  });
});

// ----- fix 9: a sign-out the server never confirmed must not look like a successful one -----

describe("sign-out that the server never confirms", () => {
  it("hides patient data and offers to try again, instead of showing the login page", async () => {
    signedInAsReception();
    server.use(http.post("/auth/logout", () => HttpResponse.error()));
    renderApp();

    await screen.findByRole("heading", { name: "Reception" });
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /sign out/i }));

    await screen.findByText(/not signed out yet: no connection/i);
    expect(screen.queryByText(/today's queue/i)).not.toBeInTheDocument(); // patient data hidden
    expect(screen.queryByLabelText(/username/i)).not.toBeInTheDocument(); // not the login page
    expect(screen.getByRole("button", { name: /try again/i })).toBeInTheDocument();
  });

  it("signs out normally once the retried request is confirmed", async () => {
    signedInAsReception();
    let fail = true;
    server.use(http.post("/auth/logout", () => {
      if (fail) return HttpResponse.error();
      return new HttpResponse(null, { status: 204 });
    }));
    renderApp();

    await screen.findByRole("heading", { name: "Reception" });
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /sign out/i }));
    await screen.findByText(/not signed out yet: no connection/i);

    fail = false;
    await user.click(screen.getByRole("button", { name: /try again/i }));
    await waitFor(() => expect(screen.getByLabelText(/username/i)).toBeInTheDocument());
  });

  async function pressSignOut() {
    await screen.findByRole("heading", { name: "Reception" });
    await userEvent.setup().click(screen.getByRole("button", { name: /sign out/i }));
  }

  it("shows the login page when sign-out answers 401: the session had already ended", async () => {
    signedInAsReception();
    server.use(http.post("/auth/logout", () =>
      HttpResponse.json(errorBody("not_logged_in", "log in to continue"), { status: 401 })));
    renderApp();
    await pressSignOut();

    await screen.findByLabelText(/username/i);
    expect(screen.queryByText(/not signed out yet/i)).not.toBeInTheDocument();
  });

  it("forgets the failed sign-out when the session expires, so the next login works", async () => {
    signedInAsReception();
    server.use(http.post("/auth/logout", () => HttpResponse.error()));
    renderApp();
    await pressSignOut();
    await screen.findByText(/not signed out yet/i);

    act(() => void window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT)));
    await signIn("test-reception");

    await screen.findByRole("heading", { name: "Reception" });
    expect(screen.queryByText(/not signed out yet/i)).not.toBeInTheDocument();
  });
});

describe("sign-out that the server refuses", () => {
  it("says so and stays signed in", async () => {
    signedInAsReception();
    server.use(http.post("/auth/logout", () => HttpResponse.json(
      errorBody("csrf", "the security token is missing or wrong"), { status: 403 })));
    renderApp();
    await screen.findByRole("heading", { name: "Reception" });
    await userEvent.setup().click(screen.getByRole("button", { name: /sign out/i }));

    await screen.findByText(/did not sign you out: the security token is missing or wrong/i);
    expect(screen.getByRole("heading", { name: "Reception" })).toBeInTheDocument();
    expect(screen.queryByLabelText(/username/i)).not.toBeInTheDocument();
  });
});

/** Every request path the app sends while `run` happens. */
async function pathsDuring(run: () => Promise<void>): Promise<string[]> {
  const paths: string[] = [];
  const record = ({ request }: { request: Request }) => void paths.push(new URL(request.url).pathname);
  server.events.on("request:start", record);
  try {
    await run();
  } finally {
    server.events.removeListener("request:start", record);
  }
  return paths;
}

describe("Admin and the other roles are kept apart", () => {
  it("an Admin never asks for a live queue or an estimate, on any tab", async () => {
    server.use(
      http.get("/auth/me", () => HttpResponse.json(IDENTITY_ADMIN)),
      http.get("/admin/users", () => HttpResponse.json([])),
      http.get("/admin/doctors", () => HttpResponse.json(DOCTORS)),
      http.get("/admin/specialties", () => HttpResponse.json(["Cardiology"])),
      http.get("/admin/schedules/:id", () =>
        HttpResponse.json({ doctor_id: "D-CAR-01", weekly: [], dates: [] })),
      http.get("/admin/audit/actions", () => HttpResponse.json([])),
      http.get("/admin/audit/changes", () => HttpResponse.json([])),
    );
    const paths = await pathsDuring(async () => {
      renderApp();
      const user = userEvent.setup();
      await screen.findByRole("heading", { name: "Staff accounts" });
      await user.click(screen.getByRole("button", { name: "Doctors" }));
      await screen.findByTestId("doctor-row-D-CAR-01");
      await user.click(screen.getByRole("button", { name: "Working hours" }));
      await screen.findByText("Usual week");
      await user.click(screen.getByRole("button", { name: "History" }));
      await screen.findByText("Nothing yet.");
      await user.click(screen.getByRole("button", { name: "Admin changes" }));
      await waitFor(() => expect(screen.getAllByText("Nothing yet.")).toHaveLength(2));
    });
    expect(paths.filter((p) => /^\/(queues|predictions|doctors|visits)/.test(p))).toEqual([]);
    expect(paths.filter((p) => p.startsWith("/admin"))).not.toEqual([]);
  });

  it.each([
    ["Reception", IDENTITY_RECEPTION],
    ["Nurse", IDENTITY_NURSE],
    ["Doctor", IDENTITY_DOCTOR],
  ])("a %s never sees an admin screen or sends an admin request", async (role, identity) => {
    server.use(
      http.get("/auth/me", () => HttpResponse.json(identity)),
      http.get("/doctors", () => HttpResponse.json(DOCTORS)),
    );
    const paths = await pathsDuring(async () => {
      renderApp();
      await screen.findByRole("heading", { level: 1, name: role });
      await screen.findByRole("table");
    });
    expect(paths.filter((p) => p.startsWith("/admin"))).toEqual([]);
    expect(screen.queryByRole("button", { name: "Working hours" })).not.toBeInTheDocument();
  });
});

describe("A session that ends on its own", () => {
  it("is not blamed on inactivity: an admin may have changed the account", async () => {
    signedInAsReception();
    renderApp();
    await screen.findByRole("heading", { level: 1, name: "Reception" });

    act(() => void window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT)));

    expect(await screen.findByText("Your session has ended. Please sign in again."))
      .toBeInTheDocument();
    expect(screen.queryByText(/inactivity/i)).not.toBeInTheDocument();
  });
});
