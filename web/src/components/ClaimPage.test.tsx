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
  const ana: User = { name: "ana", role: "customer", full_name: "Ana Marin", policies: [] };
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

it("tells staff why the agents stopped, from the claim and not from the history", async () => {
  const adrian: User = { name: "adrian", role: "handler", full_name: "Adrian Pop", policies: [] };
  const claim = {
    id: "c1",
    reference: "CLM-1001",
    status: "needs_attention",
    documents: [] as string[],
    last_error: "ConnectionError('model unavailable')",
  } as Claim;
  vi.spyOn(hooks, "useClaimEvents").mockImplementation(() => {});
  vi.spyOn(api, "getClaim").mockResolvedValue(claim);
  vi.spyOn(api, "getEstimate").mockResolvedValue([]);
  vi.spyOn(api, "listFiles").mockResolvedValue([]);
  vi.spyOn(api, "getAgentRuns").mockResolvedValue([]);
  vi.spyOn(api, "getFacts").mockResolvedValue([]);
  vi.spyOn(api, "getAudit").mockResolvedValue([
    {
      id: 1,
      actor: "worker",
      action: "needs_attention",
      detail: { job_id: 7, error_type: "ConnectionError" },
      created_at: "2026-12-22T10:00:00Z",
    },
  ]);

  render(<ClaimPage id="c1" user={adrian} />);
  expect(await screen.findByText("ConnectionError('model unavailable')")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Run again" })).toBeEnabled();
});
