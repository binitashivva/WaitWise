import type { APIRequestContext, Page } from "@playwright/test";

export const DEMO_ACCOUNTS = {
  Reception: { username: "demo-reception", password: "Demo-Reception-Pw1" },
  Nurse: { username: "demo-nurse", password: "Demo-Nurse-Pw1" },
  Doctor: { username: "demo-doctor", password: "Demo-Doctor-Pw1" },
  Admin: { username: "demo-admin", password: "Demo-Admin-Pw1" },
} as const;

/** Signs in as `role`. Assumes a logged-out page -- a page already signed in as someone else
 * would show that session's screen on "/app/", never the login form; use a fresh context
 * (browser.newContext()) for each role instead of reusing one page across sign-ins. */
export async function signIn(page: Page, role: keyof typeof DEMO_ACCOUNTS) {
  const { username, password } = DEMO_ACCOUNTS[role];
  await page.goto("/app/");
  await page.getByLabel(/username/i).fill(username);
  await page.getByLabel(/password/i).fill(password);
  await page.getByRole("button", { name: /sign in/i }).click();
}

/** The test server's simulated clock, as "HH:MM" (hospital-local, no timezone math needed). */
export async function currentClockHHMM(request: APIRequestContext): Promise<string> {
  const response = await request.get("/__test__/clock");
  const { now } = (await response.json()) as { now: string };
  return now.slice(11, 16);
}

/** Jumps the simulated clock forward so it reads at least `targetHHMM`, plus a small buffer. */
export async function advanceClockTo(request: APIRequestContext, targetHHMM: string): Promise<void> {
  const nowHHMM = await currentClockHHMM(request);
  const toMinutes = (hhmm: string) => {
    const [h, m] = hhmm.split(":").map(Number);
    return h * 60 + m;
  };
  const minutes = toMinutes(targetHHMM) - toMinutes(nowHHMM) + 1; // +1 to clear the boundary
  if (minutes > 0) {
    await request.post("/__test__/clock/advance", { data: { minutes } });
  }
}

/** Advances the simulated clock forward by a fixed amount, from wherever it currently is. */
export async function advanceClockBy(request: APIRequestContext, minutes: number): Promise<void> {
  await request.post("/__test__/clock/advance", { data: { minutes } });
}

// The demo day and its safely-before-any-break starting moment (tests/e2e_server.py's
// DEMO_DAY/DEMO_START) -- known good, since the seed script itself calls a patient in right then.
export const DEMO_DAY_SAFE_MOMENT = "2026-12-28T09:35:00";

/** Jumps the simulated clock to an absolute moment -- forward or back. */
export async function jumpClockTo(request: APIRequestContext, iso: string): Promise<void> {
  await request.post("/__test__/clock/jump", { data: { to: iso } });
}
