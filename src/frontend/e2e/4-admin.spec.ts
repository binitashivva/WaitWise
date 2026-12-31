import path from "node:path";
import { fileURLToPath } from "node:url";
import { test, expect, type Browser, type Page } from "@playwright/test";
import { signIn, jumpClockTo } from "./helpers";

const here = path.dirname(fileURLToPath(import.meta.url));
const OUT_DIR = process.env.WAITWISE_SCREENSHOT_DIR ?? path.join(here, "screenshots");
const TODAY = "2027-01-05"; // a Tuesday, later than anything the other specs use
const FUTURE = "2027-01-07"; // the Thursday
const PASSWORD = "Made-Up-Admin-Pw9"; // for an account made and used only by this spec

test.describe.configure({ mode: "serial" });

let admin: Page;

async function newPage(browser: Browser): Promise<Page> {
  return (await browser.newContext()).newPage();
}
const shot = (page: Page, name: string) =>
  page.screenshot({ path: `${OUT_DIR}/${name}.png`, fullPage: true });
const tab = (name: string) => admin.getByRole("button", { name, exact: true }).click();

test.beforeAll(async ({ browser, request }) => {
  await jumpClockTo(request, `${TODAY}T08:00:00`);
  const reception = await newPage(browser);
  await signIn(reception, "Reception");
  await reception.getByRole("combobox").first().selectOption("D-ONC-01");
  await reception.getByLabel("Day", { exact: true }).selectOption(FUTURE);
  await reception.getByLabel(/patient type/i).selectOption("New");
  await reception.getByLabel(/booking time/i).fill("10:00");
  await reception.getByRole("button", { name: /book online slot/i }).click();
  await expect(reception.getByTestId("link-token-number")).toBeVisible();
  admin = await newPage(browser);
  await signIn(admin, "Admin");
});

test("staff: an account is made once, even on a double click", async () => {
  const form = admin.getByRole("form", { name: "New account" });
  await form.getByLabel("Username").fill("second-admin");
  await form.getByLabel(/^Password/).fill(PASSWORD);
  await form.getByLabel("Repeat the password").fill(PASSWORD);
  await form.getByLabel("Role").selectOption("Admin");
  await form.getByRole("button", { name: "Create account" }).dblclick();
  await expect(admin.getByText("New account second-admin: saved.")).toBeVisible();
  await expect(admin.getByTestId("user-row-second-admin")).toHaveCount(1);
  await expect(form.getByLabel(/^Password/)).toHaveValue("");
  await shot(admin, "30-admin-staff");
});

test("doctors: a new doctor is added with no hours", async () => {
  await tab("Doctors");
  await admin.getByLabel(/doctor id/i).fill("D-ONC-09");
  await admin.getByLabel("Specialization").selectOption("Oncology");
  await admin.getByRole("button", { name: "Add doctor" }).click();
  await expect(admin.getByTestId("doctor-row-D-ONC-09")).toContainText("Active");
  await shot(admin, "31-admin-doctors");
});

test("working hours: a blocked change, then a weekly change that keeps a date", async () => {
  await tab("Working hours");
  await admin.getByRole("combobox", { name: "Doctor" }).selectOption("D-ONC-01");
  await expect(admin.getByTestId("weekday-row-6")).toContainText("Day off");
  await shot(admin, "32-admin-hours");

  await admin.getByLabel("Change one date").fill(FUTURE);
  await admin.getByRole("button", { name: "Open date" }).click();
  await admin.getByLabel("Day off").check();
  await admin.getByRole("button", { name: "Save hours" }).click();
  await expect(admin.getByRole("alert")).toContainText("token 1 (10:00)");
  await shot(admin, "33-admin-hours-refused");
  await admin.getByRole("button", { name: "Cancel" }).click();

  await admin.getByRole("button", { name: "Change Thursday" }).click();
  await admin.getByLabel("Shift ends").fill("16:00");
  await shot(admin, "34-admin-hours-editor");
  await admin.getByRole("button", { name: "Save hours" }).click();
  await expect(admin.getByTestId("weekday-row-3")).toContainText("16:00");
  await expect(admin.getByTestId("kept-dates")).toBeVisible();
  await shot(admin, "35-admin-hours-kept-dates");
  await admin.getByRole("button", { name: /^Open Thu 7 Jan 2027$/ }).click();
  await expect(admin.getByRole("form", { name: /D-ONC-01: hours on Thu 7 Jan/ })).toBeVisible();
  await expect(admin.getByLabel("Shift ends")).not.toHaveValue("16:00");
});

test("history: readable lines, with no password or link", async () => {
  await tab("History");
  const actions = admin.getByTestId("history-actions");
  await expect(actions).toContainText("demo-reception (Reception) booked 10:00 for token 1");
  await shot(admin, "36-admin-history-actions");
  await tab("Admin changes");
  const changes = admin.getByTestId("history-changes");
  await expect(changes).toContainText("demo-admin created the account second-admin (Admin).");
  await expect(changes).toContainText("added the doctor D-ONC-09 (Oncology)");
  const text = (await admin.locator("body").textContent())!;
  for (const forbidden of [PASSWORD, "/p/", "/patient/", "request_id", "{"]) {
    expect(text).not.toContain(forbidden);
  }
  await shot(admin, "37-admin-history-changes");
});

test("changing one's own password leads to the sign-in page with an explanation", async ({
  browser,
}) => {
  const own = await newPage(browser);
  await own.goto("/app/");
  await own.getByLabel(/username/i).fill("second-admin");
  await own.getByLabel(/password/i).fill(PASSWORD);
  await own.getByRole("button", { name: /sign in/i }).click();
  const row = own.getByTestId("user-row-second-admin");
  await row.getByRole("button", { name: "Set password" }).click();
  const form = own.getByRole("form", { name: /new password for second-admin/i });
  await form.getByLabel(/^Password/).fill(`${PASSWORD}x`);
  await form.getByLabel("Repeat the password").fill(`${PASSWORD}x`);
  await form.getByRole("button", { name: "Set password" }).click();
  await expect(own.getByRole("alertdialog")).toContainText("You will be signed out.");
  await own.screenshot({ path: `${OUT_DIR}/38-admin-own-account-warning.png` });
  await own.getByRole("alertdialog").getByRole("button", { name: "Set password" }).click();
  await expect(own.getByText(/you changed your own account/i)).toBeVisible();
  await expect(own.getByRole("button", { name: /sign in/i })).toBeVisible();
  await shot(own, "39-admin-own-account-signed-out");
});
