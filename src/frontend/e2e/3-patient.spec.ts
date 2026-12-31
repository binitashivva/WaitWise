import path from "node:path";
import { fileURLToPath } from "node:url";
import { test, expect, devices, type Browser, type Page } from "@playwright/test";
import { signIn, jumpClockTo } from "./helpers";

const here = path.dirname(fileURLToPath(import.meta.url));
const OUT_DIR = process.env.WAITWISE_SCREENSHOT_DIR ?? path.join(here, "screenshots");
const TODAY = "2026-12-29"; // a working day; D-CAR-03 and D-GYN-01 have no queue on it yet
const FUTURE = "2026-12-31";

test.describe.configure({ mode: "serial" });

let reception: Page;
let nurse: Page;
let phone: Page;

async function newPage(browser: Browser, options = {}): Promise<Page> {
  return (await browser.newContext(options)).newPage();
}

test.beforeAll(async ({ browser, request }) => {
  await jumpClockTo(request, `${TODAY}T09:35:00`);
  reception = await newPage(browser, { permissions: ["clipboard-read", "clipboard-write"] });
  nurse = await newPage(browser);
  phone = await newPage(browser, { ...devices["Pixel 7"] });
  await signIn(reception, "Reception");
  await reception.getByRole("combobox").first().selectOption("D-CAR-03");
});

/** What "the page is opened again" looks like to it: it asks the server straight away. */
const reopen = (page: Page) =>
  page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));

const shot = (page: Page, name: string) =>
  page.screenshot({ path: `${OUT_DIR}/${name}.png`, fullPage: true });

async function copiedLink(): Promise<string> {
  await reception.getByRole("button", { name: /copy link/i }).click();
  return reception.evaluate(() => navigator.clipboard.readText());
}

async function register(): Promise<{ link: string; token: string }> {
  await reception.getByLabel(/patient type/i).selectOption("New");
  await reception.getByRole("button", { name: /register walk-in/i }).click();
  const token = (await reception.getByTestId("link-token-number").textContent())!;
  const link = await copiedLink();
  await reception.getByRole("button", { name: /^done$/i }).click();
  return { link, token };
}

async function book(time: string): Promise<{ link: string; token: string }> {
  await reception.getByLabel(/patient type/i).selectOption("Follow-up");
  await reception.getByLabel(/booking time/i).fill(time);
  await reception.getByRole("button", { name: /book online slot/i }).click();
  const token = (await reception.getByTestId("link-token-number").textContent())!;
  return { link: await copiedLink(), token };
}

const row = (token: string) => reception.getByTestId(`queue-row-${token}`);

test("a link copied from Reception follows the patient from waiting to seen", async () => {
  const { link } = await register();
  expect(link).toMatch(/\/patient\/[A-Za-z0-9_-]{43}$/);

  const requested: string[] = [];
  phone.on("request", (request) => requested.push(new URL(request.url()).pathname));
  await phone.goto(link);
  await expect(phone.getByText("You are in the queue.")).toBeVisible();
  await expect(phone.getByText(/^\d{1,2}:\d\d [ap]m – \d{1,2}:\d\d [ap]m$/)).toBeVisible();
  await expect(phone.getByText("Patients ahead: 0")).toBeVisible();
  await expect(phone).toHaveTitle("Your visit - WaitWise");
  await shot(phone, "21-patient-waiting");
  // no sideways scrolling on a phone, and nothing of the staff app is loaded or asked
  expect(await phone.evaluate(() =>
    document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
  expect(requested.filter((p) => /assets\/main-|^\/(auth|doctors|queues|predictions)/.test(p)))
    .toEqual([]);

  await signIn(nurse, "Nurse");
  await nurse.getByRole("combobox").selectOption("D-CAR-03");
  await nurse.getByRole("button", { name: /^call next/i }).click();
  await nurse.getByRole("alertdialog").getByRole("button", { name: /^call$/i }).click();
  await expect(nurse.getByRole("button", { name: /finish consultation/i })).toBeVisible();
  await reopen(phone);
  await expect(phone.getByText("Your consultation is in progress.")).toBeVisible();
  await shot(phone, "24-patient-in-consultation");

  await nurse.getByRole("button", { name: /finish consultation/i }).click();
  await nurse.getByRole("alertdialog").getByRole("button", { name: /^finish$/i }).click();
  // the dialog closes before the server answers: wait for the result itself
  await expect(nurse.getByRole("button", { name: /finish consultation/i })).toBeHidden();
  await reopen(phone);
  await expect(phone.getByText("Your visit is complete. Thank you.")).toBeVisible();
});

test("the page works in a browser signed in as staff, without sending the cookie to /p/",
  async () => {
    const { link } = await register();
    const staffTab = await reception.context().newPage();
    const asked = staffTab.waitForRequest((r) => new URL(r.url()).pathname.startsWith("/p/"));
    await staffTab.goto(link);
    expect((await (await asked).allHeaders()).cookie).toBeUndefined();
    await expect(staffTab.getByText("You are in the queue.")).toBeVisible();
    await staffTab.close();
    await reception.reload();
    await expect(reception.getByRole("heading", { level: 1, name: "Reception" })).toBeVisible();
    await reception.getByRole("combobox").first().selectOption("D-CAR-03");
  });

test("shows no range, a rough estimate and a lost connection honestly", async () => {
  const { link } = await register();
  await phone.goto(link);
  await expect(phone.getByText("You are in the queue.")).toBeVisible();

  // The server's real answer with two fields changed: the seeded day has no such cases to hand.
  const altered = (changes: object) =>
    phone.route("**/p/**", async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), ...changes } });
    });
  await altered({ waiting_range: null });
  await reopen(phone);
  await expect(phone.getByText(/no estimate is available right now/i)).toBeVisible();
  await shot(phone, "22-patient-no-range");

  await phone.unroute("**/p/**");
  await altered({ rough_estimate: true });
  await reopen(phone);
  await expect(phone.getByText(/rough estimate/i)).toBeVisible();
  await shot(phone, "23-patient-rough");

  await phone.unroute("**/p/**");
  await phone.route("**/p/**", (route) => route.abort());
  await reopen(phone);
  await expect(phone.getByText(/we cannot connect right now/i)).toBeVisible();
  await expect(phone.getByText(/estimated start/i)).toBeHidden();
  await shot(phone, "27-patient-cannot-connect");

  await phone.unroute("**/p/**");
  await phone.getByRole("button", { name: "Try again" }).click();
  await expect(phone.getByText("You are in the queue.")).toBeVisible();
});

test("booked, cancelled, replaced and wrong links", async () => {
  const booked = await book("14:30");
  await phone.goto(booked.link);
  await expect(phone.getByText(/your appointment is booked/i)).toBeVisible();
  await expect(phone.getByText("Booked: Tue 29 Dec 2026, 2:30 pm")).toBeVisible();
  await shot(phone, "20-patient-booked");

  await row(booked.token).getByRole("button", { name: "Cancel" }).click();
  await reception.getByRole("alertdialog").getByRole("button", { name: "Cancel visit" }).click();
  await expect(row(booked.token)).toContainText("Cancelled");
  await reopen(phone);
  await expect(phone.getByText(/this visit has been cancelled/i)).toBeVisible();
  await shot(phone, "25-patient-cancelled");

  await row(booked.token).getByRole("button", { name: "Replace link" }).click();
  await expect(reception.getByTestId("link-token-number")).toHaveText(booked.token);
  const replacement = await copiedLink();
  expect(replacement).not.toBe(booked.link);
  await reopen(phone);
  await expect(phone.getByText(/this link is not valid/i)).toBeVisible();
  await phone.goto(replacement);
  await expect(phone.getByText(/this visit has been cancelled/i)).toBeVisible();

  await phone.goto("/patient/not-a-real-link");
  await expect(phone.getByText(/this link is not valid/i)).toBeVisible();
  await shot(phone, "26-patient-link-not-valid");
});

test("Reception books a future day and sees only that day's bookings", async () => {
  await reception.getByLabel("Day", { exact: true }).selectOption(FUTURE);
  await expect(reception.getByText("Showing Thu 31 Dec 2026, not today.")).toBeVisible();
  const { link, token } = await book("11:00");
  await expect(reception.getByTestId("link-date")).toHaveText("Thu 31 Dec 2026");
  await expect(row(token).getByRole("button", { name: "Cancel" })).toBeVisible();
  await expect(reception.getByRole("button", { name: /mark arrived|register walk-in/i }))
    .toHaveCount(0);
  await expect(reception.getByText("Estimated start")).toHaveCount(0);
  await shot(reception, "28-reception-future-day");

  await phone.goto(link);
  await expect(phone.getByText("Booked: Thu 31 Dec 2026, 11:00 am")).toBeVisible();
  await reception.getByRole("button", { name: /back to today/i }).click();
});

test("the Nurse page says who is due next", async () => {
  await reception.getByRole("combobox").first().selectOption("D-GYN-01");
  const { token } = await book("10:30");
  await row(token).getByRole("button", { name: /mark arrived/i }).click();
  await expect(row(token)).toContainText("Waiting");

  await nurse.getByRole("combobox").selectOption("D-GYN-01");
  await expect(nurse.getByText(`Nobody is due yet: token ${token} is booked for 10:30.`))
    .toBeVisible();
  await shot(nurse, "29-nurse-nobody-due");
});

test("a link stops working after its visit day", async ({ request }) => {
  await reception.getByRole("combobox").first().selectOption("D-CAR-03");
  const { link } = await register();
  await phone.goto(link);
  await expect(phone.getByText("You are in the queue.")).toBeVisible();
  await jumpClockTo(request, "2026-12-30T00:05:00");
  await reopen(phone);
  await expect(phone.getByText(/this link is not valid/i)).toBeVisible();
});
