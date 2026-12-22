import { act, cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, api } from "../api";
import * as hooks from "../hooks";
import type { Claim, User } from "../types";
import { ClaimPage } from "./ClaimPage";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("keeps a half-written answer when a refresh fails", async () => {
  const ana: User = { name: "ana", role: "customer", label: "Ana" };
  const claim = {
    id: "c1",
    reference: "CLM-1001",
    customer_status: "We need something from you",
    question: ["police_report"],
  } as Claim;
  let refresh = () => {};
  vi.spyOn(hooks, "useClaimEvents").mockImplementation((_, onChange) => {
    refresh = onChange;
  });
  vi.spyOn(api, "getEstimate").mockResolvedValue([]);
  vi.spyOn(api, "listFiles").mockResolvedValue([]);
  const getClaim = vi.spyOn(api, "getClaim").mockResolvedValue(claim);

  render(<ClaimPage id="c1" user={ana} />);
  await userEvent.type(await screen.findByLabelText("Message"), "The report is");
  getClaim.mockRejectedValue(new ApiError(502, "Bad Gateway"));
  await act(async () => refresh());

  expect(await screen.findByText(/Could not refresh this claim: Bad Gateway/)).toBeInTheDocument();
  expect(screen.getByLabelText("Message")).toHaveValue("The report is");
});
