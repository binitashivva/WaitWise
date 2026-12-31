import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { delay, http, HttpResponse } from "msw";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { App } from "../../App";
import type { AdminUser, AuditChange, Schedule } from "../../api/types";
import { DOCTORS, IDENTITY_ADMIN } from "../../test/fixtures";
import { errorBody } from "../../test/handlers";
import { server } from "../../test/server";

const HOURS = { shift_start: "09:00", shift_end: "17:00",
  breaks: [["13:00", "14:00"]] as [string, string][] };
const person = (id: number, username: string, role: AdminUser["role"],
  doctor_id: string | null = null): AdminUser => ({ id, username, role, doctor_id, active: true });

let users: AdminUser[];
let schedule: Schedule;
let changes: AuditChange[];
let today: string;
/** Every write the screen sends: "PATCH /admin/users/2" and its body. */
let sent: { what: string; body: any }[];

beforeEach(() => {
  today = "2026-12-29";
  users = [person(1, "test-admin", "Admin"), person(2, "rita", "Reception"),
    person(3, "dana", "Doctor", "D-CAR-01")];
  schedule = { doctor_id: "D-CAR-01", weekly: [{ weekday: 0, hours: HOURS }], dates: [] };
  changes = [];
  sent = [];
  server.use(
    http.get("/auth/me", () => HttpResponse.json({ ...IDENTITY_ADMIN, today })),
    http.get("/admin/users", () => HttpResponse.json(users)),
    http.get("/admin/doctors", () => HttpResponse.json(DOCTORS)),
    http.get("/admin/specialties", () => HttpResponse.json(["Cardiology", "Oncology"])),
    http.get("/admin/schedules/:id", () => HttpResponse.json(schedule)),
    http.get("/admin/audit/actions", () => HttpResponse.json([])),
    http.get("/admin/audit/changes", ({ request }) => {
      const before = Number(new URL(request.url).searchParams.get("before_id") ?? Infinity);
      return HttpResponse.json(changes.filter((c) => c.id < before).slice(0, 50));
    }),
  );
});

/** Records a write and answers it. */
function on(method: "post" | "patch" | "put", path: string, answer: () => Response) {
  server.use(
    http[method](path, async ({ request }) => {
      sent.push({ what: `${request.method} ${new URL(request.url).pathname}`,
        body: await request.json() });
      return answer();
    }),
  );
}
const ok = () => HttpResponse.json({});

async function open(tab?: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>,
  );
  const user = userEvent.setup();
  await screen.findByTestId("user-row-rita");
  if (tab) await user.click(screen.getByRole("button", { name: tab }));
  return user;
}

/** What coming back to the browser tab does: every visible list is fetched again. */
const refresh = () => act(async () => {
  window.dispatchEvent(new Event("visibilitychange"));
  await delay(50);
});
const row = (name: string) => within(screen.getByTestId(`user-row-${name}`));
const dialog = () => screen.getByRole("alertdialog");
/** The "new password" form: the "new account" form has password fields too. */
const passwordForm = () => within(screen.getByRole("form", { name: /new password for/i }));

describe("Staff accounts", () => {
  it("sends a role and its linked doctor in one request, after a confirmation", async () => {
    on("patch", "/admin/users/:id", ok);
    const user = await open();

    await user.click(row("rita").getByRole("button", { name: "Change role" }));
    await user.selectOptions(screen.getByLabelText("New role"), "Doctor");
    expect(screen.getByRole("button", { name: "Save role" })).toBeDisabled(); // no doctor yet
    await user.selectOptions(screen.getByLabelText("Linked doctor"), "D-GYN-01");
    await user.click(screen.getByRole("button", { name: "Save role" }));
    expect(dialog()).toHaveTextContent("This person will be signed out.");
    expect(sent).toEqual([]);
    await user.dblClick(within(dialog()).getByRole("button", { name: "Change" }));

    await screen.findByText("Account rita: saved.");
    expect(sent).toEqual([{ what: "PATCH /admin/users/2",
      body: { role: "Doctor", doctor_id: "D-GYN-01" } }]);
  });

  it("removes the linked doctor when the role stops being Doctor", async () => {
    on("patch", "/admin/users/:id", ok);
    const user = await open();
    await user.click(row("dana").getByRole("button", { name: "Change role" }));
    await user.selectOptions(screen.getByLabelText("New role"), "Nurse");
    await user.click(screen.getByRole("button", { name: "Save role" }));
    await user.click(within(dialog()).getByRole("button", { name: "Change" }));
    await screen.findByText("Account dana: saved.");
    expect(sent[0].body).toEqual({ role: "Nurse", doctor_id: null });
  });

  it("keeps the open form on its account while the list refreshes", async () => {
    on("patch", "/admin/users/:id", ok);
    const user = await open();
    await user.click(row("rita").getByRole("button", { name: "Set password" }));
    await user.type(passwordForm().getByLabelText(/^Password/), "a-long-password-1");

    users = [person(9, "aaron", "Nurse"), ...users.slice().reverse()];
    await refresh();
    await screen.findByTestId("user-row-aaron");

    expect(passwordForm().getByLabelText(/^Password/)).toHaveValue("a-long-password-1");
    await user.type(passwordForm().getByLabelText("Repeat the password"), "a-long-password-1");
    await user.click(within(screen.getByRole("form", { name: /new password for rita/i }))
      .getByRole("button", { name: "Set password" }));
    expect(dialog()).toHaveTextContent("This person will be signed out.");
    await user.click(within(dialog()).getByRole("button", { name: "Set password" }));
    await screen.findByText("Password of rita: saved.");
    expect(sent).toEqual([{ what: "PATCH /admin/users/2",
      body: { password: "a-long-password-1" } }]);
  });

  it("shows the server's refusal", async () => {
    on("patch", "/admin/users/:id", () => HttpResponse.json(
      errorBody("rejected", "this is the last active admin"), { status: 409 }));
    const user = await open();
    await user.click(row("test-admin").getByRole("button", { name: "Deactivate" }));
    expect(dialog()).toHaveTextContent("This is your own account. You will be signed out.");
    await user.click(within(dialog()).getByRole("button", { name: "Deactivate" }));
    expect(await screen.findByText(/this is the last active admin/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Admin" })).toBeInTheDocument();
  });

  async function changeOwn(user: ReturnType<typeof userEvent.setup>, kind: string) {
    const own = row("test-admin");
    if (kind === "password") {
      await user.click(own.getByRole("button", { name: "Set password" }));
      await user.type(passwordForm().getByLabelText(/^Password/), "a-long-password-1");
      await user.type(passwordForm().getByLabelText("Repeat the password"), "a-long-password-1");
      await user.click(within(screen.getByRole("form", { name: /new password/i }))
        .getByRole("button", { name: "Set password" }));
      await user.click(within(dialog()).getByRole("button", { name: "Set password" }));
    } else if (kind === "role") {
      await user.click(own.getByRole("button", { name: "Change role" }));
      await user.selectOptions(screen.getByLabelText("New role"), "Nurse");
      await user.click(screen.getByRole("button", { name: "Save role" }));
      await user.click(within(dialog()).getByRole("button", { name: "Change" }));
    } else {
      await user.click(own.getByRole("button", { name: "Deactivate" }));
      await user.click(within(dialog()).getByRole("button", { name: "Deactivate" }));
    }
  }

  it.each(["password", "role", "active state"])(
    "goes to the sign-in page with an explanation after changing one's own %s", async (kind) => {
      on("patch", "/admin/users/:id", ok);
      const user = await open();
      await changeOwn(user, kind);
      expect(await screen.findByText(/you changed your own account/i)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /sign in/i })).toBeInTheDocument();
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });

  it("explains it too when the answer is lost but the session has ended", async () => {
    let changed = false;
    on("patch", "/admin/users/:id", () => {
      changed = true;
      return HttpResponse.error();
    });
    server.use(http.get("/auth/me", () => changed
      ? HttpResponse.json(errorBody("not_logged_in", "log in"), { status: 401 })
      : HttpResponse.json(IDENTITY_ADMIN)));
    const user = await open();
    await changeOwn(user, "role");
    expect(await screen.findByText(/you changed your own account/i)).toBeInTheDocument();
    expect(sent).toHaveLength(1);
  });

  it("sends a new account once, forgets the password, and does not retry a lost answer", async () => {
    on("post", "/admin/users", () => HttpResponse.error());
    const user = await open();
    const form = within(screen.getByRole("form", { name: "New account" }));
    await user.type(form.getByLabelText("Username"), "nina");
    await user.type(form.getByLabelText(/^Password/), "a-long-password-1");
    await user.type(form.getByLabelText("Repeat the password"), "a-long-password-1");
    users = [...users, person(4, "nina", "Reception")]; // the server did make it
    await user.click(form.getByRole("button", { name: "Create account" }));

    expect(await screen.findByText(/not confirmed\. check the list/i)).toBeInTheDocument();
    expect(form.getByLabelText(/^Password/)).toHaveValue("");
    expect(form.getByLabelText("Repeat the password")).toHaveValue("");
    await screen.findByTestId("user-row-nina"); // the list was reloaded
    expect(screen.queryByRole("button", { name: /try again/i })).not.toBeInTheDocument();
    await act(() => delay(1200)); // past the first automatic retry, had there been one
    expect(sent).toHaveLength(1);
    expect(document.body.innerHTML).not.toContain("a-long-password-1");
  });
});

describe("Leaving the Staff tab", () => {
  it("clears both password fields of a new account, but not the name or role", async () => {
    const user = await open();
    const form = within(screen.getByRole("form", { name: "New account" }));
    await user.type(form.getByLabelText("Username"), "nina");
    await user.selectOptions(form.getByLabelText("Role"), "Nurse");
    await user.type(form.getByLabelText(/^Password/), "a-long-password-1");
    await user.type(form.getByLabelText("Repeat the password"), "a-long-password-1");

    await user.click(screen.getByRole("button", { name: "Doctors" }));
    await user.click(screen.getByRole("button", { name: "Staff" }));

    expect(form.getByLabelText(/^Password/)).toHaveValue("");
    expect(form.getByLabelText("Repeat the password")).toHaveValue("");
    expect(form.getByLabelText("Username")).toHaveValue("nina");
    expect(form.getByLabelText("Role")).toHaveValue("Nurse");
  });
});

describe("Doctors", () => {
  it("adds a doctor with a specialization from the server, and confirms a deactivation", async () => {
    on("post", "/admin/doctors", ok);
    on("patch", "/admin/doctors/:id", ok);
    const user = await open("Doctors");
    await screen.findByTestId("doctor-row-D-CAR-01");
    expect(screen.getByText(/no working hours yet/)).toHaveTextContent(/rough/);
    await user.type(screen.getByLabelText(/doctor id/i), "d-onc-09");
    await user.selectOptions(screen.getByLabelText("Specialization"), "Oncology");
    await user.click(screen.getByRole("button", { name: "Add doctor" }));
    await screen.findByText("New doctor D-ONC-09: saved.");
    await user.click(within(screen.getByTestId("doctor-row-D-CAR-01"))
      .getByRole("button", { name: "Deactivate" }));
    await user.click(within(dialog()).getByRole("button", { name: "Deactivate" }));
    await screen.findByText("Doctor D-CAR-01: saved.");
    expect(sent).toEqual([
      { what: "POST /admin/doctors",
        body: { doctor_id: "D-ONC-09", specialization: "Oncology" } },
      { what: "PATCH /admin/doctors/D-CAR-01", body: { active: false } },
    ]);
  });
});

describe("Working hours", () => {
  it("shows all seven days, and offers each date that kept its old hours", async () => {
    on("put", "/admin/schedules/:id/weekly/:weekday", () => {
      schedule = { ...schedule, dates: [{ date: "2027-01-04", hours: HOURS }] };
      return HttpResponse.json({ dates_with_a_queue: ["2027-01-04"] });
    });
    const user = await open("Working hours");
    await screen.findByTestId("weekday-row-0");
    expect(screen.getByTestId("weekday-row-0")).toHaveTextContent("09:00–17:00");
    expect(screen.getByTestId("weekday-row-6")).toHaveTextContent("SundayDay off");

    await user.click(screen.getByRole("button", { name: "Change Monday" }));
    await user.clear(screen.getByLabelText("Shift ends"));
    await user.type(screen.getByLabelText("Shift ends"), "16:00");
    await user.click(screen.getByRole("button", { name: "Save hours" }));

    await user.click(await screen.findByRole("button", { name: "Open Mon 4 Jan 2027" }));
    expect(screen.getByRole("form", { name: /hours on Mon 4 Jan 2027/ })).toBeInTheDocument();
    expect(screen.getByLabelText("Shift ends")).toHaveValue("17:00"); // the old hours
    expect(sent[0].what).toBe("PUT /admin/schedules/D-CAR-01/weekly/0");
    expect(sent[0].body.hours.shift_end).toBe("16:00");
  });

  it("keeps the open editor on its day and typed values while refreshing, and shows what " +
    "blocks a change", async () => {
    on("put", "/admin/schedules/:id/dates/:day", () => HttpResponse.json(errorBody("rejected",
      "these bookings would fall outside the new hours: token 1 (11:00)"), { status: 409 }));
    const user = await open("Working hours");
    await screen.findByTestId("weekday-row-0");
    await user.type(screen.getByLabelText("Change one date"), "2027-01-04");
    await user.click(screen.getByRole("button", { name: "Open date" }));
    await user.click(screen.getByLabelText("Day off"));

    schedule = { ...schedule, weekly: [], dates: [{ date: "2027-01-04", hours: HOURS }] };
    await refresh();
    await screen.findByTestId("date-row-2027-01-04");
    expect(screen.getByLabelText("Day off")).toBeChecked();

    await user.click(screen.getByRole("button", { name: "Save hours" }));
    expect(await screen.findByText(/token 1 \(11:00\)/)).toBeInTheDocument();
    expect(screen.getByRole("form", { name: /4 Jan 2027/ })).toBeInTheDocument(); // still open
    await user.click(screen.getByRole("button", { name: "Change Tuesday" }));
    expect(screen.queryByText(/token 1 \(11:00\)/)).not.toBeInTheDocument();
    expect(sent[0]).toMatchObject({ what: "PUT /admin/schedules/D-CAR-01/dates/2027-01-04",
      body: { hours: null } });
  });

  it("tries a lost hours change again with the same request id", async () => {
    let fail = true;
    on("put", "/admin/schedules/:id/dates/:day",
      () => (fail ? HttpResponse.error() : HttpResponse.json({ saved: true })));
    const user = await open("Working hours");
    await screen.findByTestId("weekday-row-0");
    await user.type(screen.getByLabelText("Change one date"), "2027-01-04");
    await user.click(screen.getByRole("button", { name: "Open date" }));
    await user.click(screen.getByRole("button", { name: "Save hours" }));
    await screen.findByRole("button", { name: "Try again" }, { timeout: 12_000 });
    fail = false;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByText(/D-CAR-01 hours on Mon 4 Jan 2027: saved/);
    expect(new Set(sent.map((s) => s.body.request_id)).size).toBe(1);
  }, 20_000);

  it("takes today's date from the server, also after midnight", async () => {
    await open("Working hours");
    await screen.findByTestId("weekday-row-0");
    expect(screen.getByLabelText("Change one date")).toHaveAttribute("min", "2026-12-29");
    today = "2026-12-30";
    await refresh();
    await waitFor(() => expect(screen.getByLabelText("Change one date"))
      .toHaveAttribute("min", "2026-12-30"));
    expect(screen.getByTitle("2026-12-30")).toBeInTheDocument();
  });
});

describe("History", () => {
  const change = (id: number): AuditChange => ({ id, at: "2026-12-29T09:00:00",
    username: "test-admin", action: "create_doctor", target: `D-${id}`,
    details: { specialization: "Oncology" }, token_number: null, doctor_id: null, date: null });
  const lines = () => within(screen.getByTestId("history-changes")).getAllByRole("listitem");

  it("does not move what is being read, and loads older entries", async () => {
    changes = Array.from({ length: 60 }, (_, i) => change(60 - i));
    const user = await open("History");
    await user.click(screen.getByRole("button", { name: "Admin changes" }));
    await screen.findByTestId("history-changes");
    expect(lines()).toHaveLength(50);
    expect(lines()[0]).toHaveTextContent("added the doctor D-60 (Oncology)");

    changes = [change(61), ...changes];
    await refresh();
    const show = await screen.findByRole("button", { name: "Show 1 new entry" });
    expect(lines()[0]).toHaveTextContent("D-60");

    await user.click(screen.getByRole("button", { name: "Load older" }));
    await waitFor(() => expect(lines()).toHaveLength(60));
    expect(screen.queryByRole("button", { name: "Load older" })).not.toBeInTheDocument();

    await user.click(show);
    expect(lines()).toHaveLength(61);
    expect(lines()[0]).toHaveTextContent("D-61");
  });
});

describe("History restarted while older entries are loading", () => {
  const change = (id: number): AuditChange => ({ id, at: "2026-12-29T09:00:00",
    username: "test-admin", action: "create_doctor", target: `D-${id}.`,
    details: { specialization: "Oncology" }, token_number: null, doctor_id: null, date: null });
  const upTo = (newest: number) => Array.from({ length: newest }, (_, i) => change(newest - i));
  const lines = () => within(screen.getByTestId("history-changes")).getAllByRole("listitem");

  it("drops the late page, leaves no gap, and can still load older", async () => {
    let release = () => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    let olderRequests = 0;
    changes = upTo(60);
    server.use(http.get("/admin/audit/changes", async ({ request }) => {
      const before = new URL(request.url).searchParams.get("before_id");
      const page = changes.filter((c) => c.id < Number(before ?? Infinity)).slice(0, 50);
      if (before && ++olderRequests === 1) await held;
      return HttpResponse.json(page);
    }));
    const user = await open("History");
    await user.click(screen.getByRole("button", { name: "Admin changes" }));
    await screen.findByTestId("history-changes");
    await user.click(screen.getByRole("button", { name: "Load older" })); // held back

    changes = upTo(120); // more new entries than one page: the list has to start again
    await refresh();
    await user.click(await screen.findByRole("button", { name: /show 50 or more new entries/i }));
    expect(screen.getByRole("button", { name: "Load older" })).toBeEnabled();
    await act(async () => {
      release();
      await delay(50);
    });
    expect(lines()).toHaveLength(50); // the late page was not joined on

    await user.click(screen.getByRole("button", { name: "Load older" }));
    await waitFor(() => expect(lines()).toHaveLength(100));
    lines().forEach((line, i) => expect(line).toHaveTextContent(`D-${120 - i}.`));
  });
});
