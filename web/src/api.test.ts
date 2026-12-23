import { afterEach, expect, it, vi } from "vitest";
import { api, setTokenSource } from "./api";

afterEach(() => {
  vi.unstubAllGlobals();
  setTokenSource(async () => "");
});

it("deletes a draft: the API answers 204, without a body", async () => {
  vi.stubGlobal("fetch", async () => new Response(null, { status: 204 }));
  await expect(api.deleteDraft("c1")).resolves.toBeUndefined();
});

it("gives the API's reason when a draft cannot be deleted", async () => {
  const detail = "not possible while the claim is submitted";
  vi.stubGlobal("fetch", async () => Response.json({ detail }, { status: 409 }));
  await expect(api.deleteDraft("c1")).rejects.toThrow(detail);
});

it("sends a fresh token in the header of every request, also for files", async () => {
  const seen: (string | null)[] = [];
  let number = 0;
  setTokenSource(async () => `token-${++number}`);
  vi.stubGlobal("fetch", async (path: string, init: RequestInit) => {
    expect(path).not.toContain("token"); // addresses end up in logs
    seen.push(new Headers(init.headers).get("Authorization"));
    return Response.json([]);
  });
  vi.stubGlobal("URL", { createObjectURL: () => "blob:1" });
  await api.listClaims();
  expect(await api.fileUrl("c1", 7)).toBe("blob:1");
  expect(seen).toEqual(["Bearer token-1", "Bearer token-2"]);
});

it("does not ask the API when there is no token to send", async () => {
  setTokenSource(() => Promise.reject(new Error("The sign-in service does not answer.")));
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  await expect(api.listClaims()).rejects.toThrow("sign-in service");
  expect(fetch).not.toHaveBeenCalled();
});
