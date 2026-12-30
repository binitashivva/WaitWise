import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { http, HttpResponse } from "msw";
import { AuthProvider, useAuth } from "./AuthContext";
import { server } from "../test/server";

describe("AuthContext", () => {
  it("clears a failed sign-out on the next login", async () => {
    server.use(http.post("/auth/logout", () => HttpResponse.error()));
    const { result } = renderHook(() => useAuth(), { wrapper: AuthProvider });
    await waitFor(() => expect(result.current.identity).not.toBeNull());

    await act(() => result.current.logout());
    expect(result.current.signOutFailed).toBe(true);

    await act(() => result.current.login("test-reception", "whatever-12345"));
    expect(result.current.signOutFailed).toBe(false);
  });
});
