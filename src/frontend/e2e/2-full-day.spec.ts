import { test, expect } from "@playwright/test";
import { signIn } from "./helpers";

test.describe.configure({ mode: "serial" }); // one shared seeded server; order matters

test("reception registers a walk-in and sees the token and a copyable link", async ({ page }) => {
  await signIn(page, "Reception");
  await expect(page.getByRole("heading", { level: 1, name: "Reception" })).toBeVisible();

  await page.getByLabel(/patient type/i).selectOption("New");
  await page.getByRole("button", { name: /register walk-in/i }).click();

  await expect(page.getByRole("button", { name: /copy link/i })).toBeVisible();
  await expect(page.getByText(/\d+/).first()).toBeVisible(); // the token number
});

test("the doctor sees their own queue and can finish the ongoing consultation", async ({ page }) => {
  await signIn(page, "Doctor");
  await expect(page.getByRole("heading", { level: 1, name: "Doctor" })).toBeVisible();
  await expect(page.getByText(/D-CAR-01/)).toBeVisible();

  const finish = page.getByRole("button", { name: /finish consultation/i });
  await expect(finish).toBeVisible({ timeout: 10_000 });
  await finish.click();
  await expect(page.getByRole("alertdialog")).toBeVisible();
  await page.getByRole("button", { name: /^finish$/i }).click();
  await expect(page.getByRole("alertdialog")).toBeHidden();
});

test("the nurse calls the next patient after confirming", async ({ page }) => {
  await signIn(page, "Nurse");
  await expect(page.getByRole("heading", { level: 1, name: "Nurse" })).toBeVisible();

  const callNext = page.getByRole("button", { name: /call next/i });
  await expect(callNext).toBeVisible({ timeout: 10_000 });
  await callNext.click();
  await expect(page.getByRole("alertdialog")).toBeVisible();
  await page.getByRole("button", { name: /^call$/i }).click();
  await expect(page.getByRole("alertdialog")).toBeHidden();
});

test("'today' comes from the server's clock, and moves on once that date changes", async ({
  page,
  request,
}) => {
  await signIn(page, "Reception");
  await expect(page.getByRole("heading", { level: 1, name: "Reception" })).toBeVisible();
  const before = await page.locator(".today").textContent();

  // A 20-hour jump crosses midnight but also exceeds the 30-minute idle timeout, as it should --
  // this checks the date itself comes from the server, not that one session survives a jump
  // no real clock ever makes: wait for the resulting sign-out, then sign in again and read the
  // new "today" from the login response.
  await request.post("/__test__/clock/advance", { data: { minutes: 20 * 60 } });
  await expect(page.getByLabel(/username/i)).toBeVisible({ timeout: 30_000 });
  await signIn(page, "Reception");
  await expect(page.getByRole("heading", { level: 1, name: "Reception" })).toBeVisible();

  await expect(page.locator(".today")).not.toHaveText(before ?? "");
});
