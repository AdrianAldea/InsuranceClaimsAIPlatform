import { afterEach, expect, it, vi } from "vitest";
import { api } from "./api";

afterEach(() => vi.unstubAllGlobals());

it("deletes a draft: the API answers 204, without a body", async () => {
  vi.stubGlobal("fetch", async () => new Response(null, { status: 204 }));
  await expect(api.deleteDraft("c1")).resolves.toBeUndefined();
});

it("gives the API's reason when a draft cannot be deleted", async () => {
  const detail = "not possible while the claim is submitted";
  vi.stubGlobal("fetch", async () => Response.json({ detail }, { status: 409 }));
  await expect(api.deleteDraft("c1")).rejects.toThrow(detail);
});
