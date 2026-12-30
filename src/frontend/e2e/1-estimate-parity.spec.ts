import { test, expect } from "@playwright/test";
import { signIn } from "./helpers";

test.describe.configure({ mode: "serial" }); // shares the seeded server with the other specs

// Regression test for the bug where Reception showed a bare dash for a waiting patient's
// estimate while Nurse and Doctor showed the real range. Checks the opposite: whatever any
// one role shows for a given waiting patient, the other two show exactly the same thing. Each
// role gets its own browser context (three different staff members, three different devices),
// so there is no session to sign out of between them.
test("reception, nurse and doctor see the same estimate for the same waiting patient", async ({
  browser,
}) => {
  async function estimateTextFor(role: "Reception" | "Nurse" | "Doctor"): Promise<string> {
    const context = await browser.newContext();
    try {
      const page = await context.newPage();
      await signIn(page, role);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      const row = page.getByTestId("queue-row-2"); // the seeded walk-in that is still waiting
      await expect(row).toBeVisible();
      const estimate = row.getByTestId("estimate");
      await expect(estimate).not.toHaveText("", { timeout: 10_000 });
      return await estimate.innerText();
    } finally {
      await context.close();
    }
  }

  const receptionText = await estimateTextFor("Reception");
  const nurseText = await estimateTextFor("Nurse");
  const doctorText = await estimateTextFor("Doctor");

  expect(nurseText).toBe(receptionText);
  expect(doctorText).toBe(receptionText);
});
