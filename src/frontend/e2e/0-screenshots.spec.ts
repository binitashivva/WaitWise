import path from "node:path";
import { fileURLToPath } from "node:url";
import { test, expect } from "@playwright/test";
import { signIn, advanceClockTo, advanceClockBy, jumpClockTo, DEMO_DAY_SAFE_MOMENT } from "./helpers";

// Overridable so a one-off run (or CI) can point elsewhere; the default is a git-ignored
// folder inside the repo, so a plain checkout always has somewhere to write.
const here = path.dirname(fileURLToPath(import.meta.url));
const OUT_DIR = process.env.WAITWISE_SCREENSHOT_DIR ?? path.join(here, "screenshots");

test.describe.configure({ mode: "serial" });

test("screenshot: login page", async ({ page }) => {
  await page.goto("/app/");
  await page.getByLabel(/username/i).waitFor();
  await page.screenshot({ path: `${OUT_DIR}/1-login.png`, fullPage: true });
});

test("screenshot: reception screen", async ({ page }) => {
  await signIn(page, "Reception");
  await page.getByRole("heading", { level: 1, name: "Reception" }).waitFor();
  await page.getByText(/today's queue/i).waitFor();
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: `${OUT_DIR}/2-reception.png`, fullPage: true });
});

test("screenshot: nurse screen", async ({ page }) => {
  await signIn(page, "Nurse");
  await page.getByRole("heading", { level: 1, name: "Nurse" }).waitFor();
  await page.getByText(/queue/i).first().waitFor();
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: `${OUT_DIR}/3-nurse.png`, fullPage: true });
});

test("screenshot: doctor screen", async ({ page }) => {
  await signIn(page, "Doctor");
  await page.getByRole("heading", { level: 1, name: "Doctor" }).waitFor();
  await page.getByText(/D-CAR-01/).waitFor();
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: `${OUT_DIR}/4-doctor.png`, fullPage: true });
});

test("screenshot: finished consultation with Call next showing", async ({ page }) => {
  await signIn(page, "Doctor");
  await expect(page.getByRole("heading", { level: 1, name: "Doctor" })).toBeVisible();

  const finish = page.getByRole("button", { name: /finish consultation/i });
  await expect(finish).toBeVisible({ timeout: 10_000 });
  await finish.click();
  await expect(page.getByRole("alertdialog")).toBeVisible();
  await page.getByRole("button", { name: /^finish$/i }).click();
  await expect(page.getByRole("alertdialog")).toBeHidden();

  const callNext = page.getByRole("button", { name: /call next/i });
  await expect(callNext).toBeVisible({ timeout: 10_000 });
  await page.screenshot({ path: `${OUT_DIR}/5-call-next.png`, fullPage: true });

  // Call that patient in, so later tests (and the rest of the demo) still have someone
  // in consultation, as the seeded day started with.
  await callNext.click();
  await expect(page.getByRole("alertdialog")).toBeVisible();
  await page.getByRole("button", { name: /^call$/i }).click();
  await expect(page.getByRole("alertdialog")).toBeHidden();
});

test("screenshot: a new patient's token and link", async ({ page }) => {
  await signIn(page, "Reception");
  await expect(page.getByRole("heading", { level: 1, name: "Reception" })).toBeVisible();

  await page.getByLabel(/patient type/i).selectOption("Follow-up");
  await page.getByRole("button", { name: /register walk-in/i }).click();
  await expect(page.getByRole("button", { name: /copy link/i })).toBeVisible();
  await page.screenshot({ path: `${OUT_DIR}/6-new-patient-link.png`, fullPage: true });
});

test("screenshot: the link box after registering, then booking, another patient", async ({ page }) => {
  await signIn(page, "Reception");
  await expect(page.getByRole("heading", { level: 1, name: "Reception" })).toBeVisible();

  await page.getByLabel(/patient type/i).selectOption("New");
  await page.getByRole("button", { name: /register walk-in/i }).click();
  await expect(page.getByRole("button", { name: /copy link/i })).toBeVisible();

  // Book a second patient without closing the first box: only the latest action's result (this
  // booking, not the earlier registration) should be showing.
  await page.getByLabel(/booking slot/i).fill("2026-12-28T14:30");
  await page.getByRole("button", { name: /book online slot/i }).click();
  await expect(page.getByRole("button", { name: /copy link/i })).toBeVisible();
  await page.screenshot({ path: `${OUT_DIR}/11-link-box-latest-only.png`, fullPage: true });
});

test("screenshot: a flagged no-show", async ({ page, request }) => {
  await signIn(page, "Reception");
  await expect(page.getByRole("heading", { level: 1, name: "Reception" })).toBeVisible();

  // A different doctor than the rest of this file's scenarios (D-CAR-01): the backend saves the
  // no-show flag automatically the next time it recalculates, which (like any action) pins that
  // doctor's queue to this moment from now on (CLAUDE.md: "if the clock steps back, an action
  // takes the previous action's time") -- doing this on D-CAR-01 would leave the full-day spec
  // that runs after this file unable to call a patient in again.
  await page.getByRole("combobox").first().selectOption("D-CAR-02");
  await page.getByLabel(/patient type/i).selectOption("New");
  await page.getByLabel(/booking slot/i).fill("2026-12-28T09:50");
  await page.getByRole("button", { name: /book online slot/i }).click();
  await expect(page.getByRole("button", { name: /copy link/i })).toBeVisible();

  // Past 30 minutes after the slot with no arrival, it is flagged automatically.
  await advanceClockTo(request, "10:21");
  await signIn(page, "Reception"); // the clock jump signs the earlier session out
  await expect(page.getByRole("heading", { level: 1, name: "Reception" })).toBeVisible();
  await page.getByRole("combobox").first().selectOption("D-CAR-02");

  await expect(page.getByText(/no-show flagged/i).first()).toBeVisible({ timeout: 10_000 });
  await page.screenshot({ path: `${OUT_DIR}/7-no-show.png`, fullPage: true });
});

test("screenshot: a confirmed no-show with Restore", async ({ page }) => {
  await signIn(page, "Reception");
  await expect(page.getByRole("heading", { level: 1, name: "Reception" })).toBeVisible();
  await page.getByRole("combobox").first().selectOption("D-CAR-02");

  const confirmButton = page.getByRole("button", { name: /confirm no-show/i });
  await expect(confirmButton).toBeVisible({ timeout: 10_000 });
  await confirmButton.click();
  await expect(page.getByRole("alertdialog")).toBeVisible();
  await page.getByRole("alertdialog").getByRole("button", { name: /confirm no-show/i }).click();
  await expect(page.getByRole("alertdialog")).toBeHidden();

  await expect(page.getByRole("button", { name: /^restore$/i })).toBeVisible({ timeout: 10_000 });
  await page.screenshot({ path: `${OUT_DIR}/13-no-show-restore.png`, fullPage: true });
});

test("screenshot: a pending emergency", async ({ page }) => {
  await signIn(page, "Nurse");
  await expect(page.getByRole("heading", { level: 1, name: "Nurse" })).toBeVisible();

  // A different doctor than the rest of this file's scenarios (D-CAR-01): starting an emergency
  // is an action, which (like every action) pins that doctor's queue to this moment from now on
  // (CLAUDE.md: "if the clock steps back, an action takes the previous action's time") -- doing
  // this here instead would leave D-CAR-01 unable to go back to a normal, pre-break state for
  // the full-day spec that runs after this file.
  await page.getByRole("combobox").selectOption("D-CAR-02");
  await page.getByRole("button", { name: /report emergency/i }).click();
  await expect(page.getByText(/1 emergency waiting/i)).toBeVisible({ timeout: 10_000 });
  await page.screenshot({ path: `${OUT_DIR}/8-pending-emergency.png`, fullPage: true });

  // A pending emergency blocks "call next" for everyone, by design (CLAUDE.md's queue rules) --
  // resolve it so it doesn't carry over if this doctor is reused by a later run.
  await page.getByRole("button", { name: /^start emergency$/i }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: /^start emergency$/i }).click();
  await expect(page.getByRole("alertdialog")).toBeHidden();
  const finishEmergency = page.getByRole("button", { name: /^finish emergency$/i });
  await expect(finishEmergency).toBeVisible({ timeout: 10_000 });
  await finishEmergency.click();
  await page.getByRole("alertdialog").getByRole("button", { name: /^finish emergency$/i }).click();
  await expect(page.getByText(/on emergency/i)).toBeHidden({ timeout: 10_000 });
});

test("screenshot: an unavailable doctor with Mark available", async ({ page }) => {
  await signIn(page, "Nurse");
  await expect(page.getByRole("heading", { level: 1, name: "Nurse" })).toBeVisible();

  // D-CAR-02 again, not D-CAR-01: marking a doctor unavailable is an action, which (like any
  // action) pins that doctor's queue to this moment from now on.
  await page.getByRole("combobox").selectOption("D-CAR-02");
  await page.getByRole("button", { name: /mark unavailable/i }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: /mark unavailable/i }).click();
  await expect(page.getByRole("alertdialog")).toBeHidden();
  await expect(page.getByRole("button", { name: /mark available/i })).toBeVisible({ timeout: 10_000 });
  await page.screenshot({ path: `${OUT_DIR}/12-unavailable.png`, fullPage: true });

  // Leave the doctor available again for anything that reuses D-CAR-02 later.
  await page.getByRole("button", { name: /mark available/i }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: /mark available/i }).click();
  await expect(page.getByRole("button", { name: /mark unavailable/i })).toBeVisible({ timeout: 10_000 });
});

test("screenshot: an out-of-date estimate", async ({ page, request }) => {
  await signIn(page, "Nurse");
  await expect(page.getByRole("heading", { level: 1, name: "Nurse" })).toBeVisible();
  await page.waitForLoadState("networkidle");

  // Past the 3-minute staleness limit, with no recalculation run in between. A small, fixed
  // advance -- not a jump to a fixed clock time -- so this stays well short of any break or
  // no-show threshold for the other doctor the full-day spec relies on after this file.
  await advanceClockBy(request, 4);
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "Nurse" })).toBeVisible();
  await expect(page.getByText(/out of date/i).first()).toBeVisible({ timeout: 10_000 });
  await page.screenshot({ path: `${OUT_DIR}/9-out-of-date.png`, fullPage: true });
});

test("screenshot: a lost connection", async ({ page }) => {
  test.setTimeout(4 * 60 * 1000);
  await signIn(page, "Nurse");
  await expect(page.getByRole("heading", { level: 1, name: "Nurse" })).toBeVisible();
  await page.waitForLoadState("networkidle");

  // Block every further request so no response can succeed, then wait past the 3-minute limit.
  await page.route("**/*", (route) => {
    const url = route.request().url();
    if (url.includes("/queues/") || url.includes("/predictions/") || url.includes("/doctors")) {
      return route.abort();
    }
    return route.continue();
  });
  await page.waitForTimeout(3 * 60 * 1000 + 10_000);
  await expect(page.getByText(/lost connection to the server/i)).toBeVisible({ timeout: 30_000 });
  await page.screenshot({ path: `${OUT_DIR}/10-lost-connection.png`, fullPage: true });
});

test("resets the simulated clock for the specs that run after this file", async ({ request }) => {
  // A safety net, not a fix in itself: this file keeps every advance well short of D-CAR-01's
  // break (11:30) so its queue is never pinned there by an automatic recalculation while this
  // file's "lost connection" test sits waiting. This just returns the clock to the start of the
  // demo day for whatever runs next.
  await jumpClockTo(request, DEMO_DAY_SAFE_MOMENT);
});
