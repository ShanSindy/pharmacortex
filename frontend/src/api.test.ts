import { describe, expect, it, vi } from "vitest";
import { ApiError, createClient } from "./api";

function res(status: number, body: unknown) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

describe("api client", () => {
  it("sends the bearer token and returns JSON", async () => {
    const fetchMock = vi.fn(() => res(200, { ok: 1 }));
    const c = createClient({ getToken: () => "t0k", onUnauthorized: vi.fn(), fetchImpl: fetchMock as unknown as typeof fetch });
    expect(await c.get("/overview")).toEqual({ ok: 1 });
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/overview");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer t0k");
  });

  it("signals unauthorized on 401 so the session can be cleared", async () => {
    const onUnauthorized = vi.fn();
    const c = createClient({ getToken: () => "old", onUnauthorized, fetchImpl: (() => res(401, { error: { code: 401, message: "invalid or expired token" } })) as unknown as typeof fetch });
    await expect(c.get("/overview")).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });

  it("surfaces the server error message without stack traces", async () => {
    const c = createClient({ getToken: () => "x", onUnauthorized: vi.fn(), fetchImpl: (() => res(403, { error: { code: 403, message: "insufficient role" } })) as unknown as typeof fetch });
    await expect(c.post("/models", {})).rejects.toMatchObject({ status: 403, message: "insufficient role" });
  });
});
