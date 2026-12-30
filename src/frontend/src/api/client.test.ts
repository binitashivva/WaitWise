import { describe, expect, it } from "vitest";
import { http, HttpResponse } from "msw";
import { server } from "../test/server";
import { apiFetch, UnknownResultError } from "./client";

describe("apiFetch", () => {
  it("sets X-Auto-Refresh only on an automatic GET, never on a write", async () => {
    const seen: Array<{ method: string; header: string | null }> = [];
    server.use(
      http.get("/doctors", ({ request }) => {
        seen.push({ method: "GET", header: request.headers.get("X-Auto-Refresh") });
        return HttpResponse.json([]);
      }),
      http.post("/visits/walk-ins", ({ request }) => {
        seen.push({ method: "POST", header: request.headers.get("X-Auto-Refresh") });
        return HttpResponse.json({});
      }),
    );

    await apiFetch("/doctors", { auto: true });
    await apiFetch("/doctors", { auto: false });
    await apiFetch("/visits/walk-ins", { method: "POST", auto: true, body: {} });

    expect(seen).toEqual([
      { method: "GET", header: "1" },
      { method: "GET", header: null },
      { method: "POST", header: null }, // auto is ignored outside GET/HEAD
    ]);
  });

  it("treats a 503 the same as a dropped connection: UnknownResultError, never ApiError", async () => {
    server.use(http.get("/doctors", () => new HttpResponse(null, { status: 503 })));
    await expect(apiFetch("/doctors")).rejects.toBeInstanceOf(UnknownResultError);
  });

  it("surfaces a 4xx as a clean ApiError carrying the backend's code and message", async () => {
    server.use(
      http.get("/doctors", () =>
        HttpResponse.json({ error: { code: "not_logged_in", message: "please sign in" } }, { status: 401 }),
      ),
    );
    await expect(apiFetch("/doctors")).rejects.toMatchObject({
      status: 401,
      code: "not_logged_in",
      message: "please sign in",
    });
  });

  it("treats a network failure as UnknownResultError, not a thrown generic error", async () => {
    server.use(http.get("/doctors", () => HttpResponse.error()));
    await expect(apiFetch("/doctors")).rejects.toBeInstanceOf(UnknownResultError);
  });
});
