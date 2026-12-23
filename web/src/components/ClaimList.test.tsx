import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError, api } from "../api";
import type { Claim, User } from "../types";
import { ClaimList } from "./ClaimList";

const handler: User = { name: "adrian", role: "handler", full_name: "Adrian Pop", policies: [] };
const claim = { id: "c1", reference: "CLM-1001", status: "submitted" } as Claim;

beforeEach(() => void vi.useFakeTimers());
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it("takes the error away once the claims load again", async () => {
  const listClaims = vi.spyOn(api, "listClaims");
  listClaims.mockRejectedValueOnce(new ApiError(502, "Bad Gateway")).mockResolvedValue([claim]);
  render(<ClaimList user={handler} />);
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(screen.getByText(/Could not load claims: Bad Gateway/)).toBeInTheDocument();
  await act(() => vi.advanceTimersByTimeAsync(5000)); // the list refreshes by itself
  expect(screen.getByText("CLM-1001")).toBeInTheDocument();
  expect(screen.queryByText(/Could not load claims/)).toBeNull();
});
