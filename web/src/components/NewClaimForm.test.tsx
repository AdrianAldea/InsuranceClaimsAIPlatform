import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "../api";
import { draftProblem } from "../helpers";
import type { Claim, User } from "../types";
import { NewClaimForm } from "./NewClaimForm";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  sessionStorage.clear();
  window.location.hash = "";
});

describe("NewClaimForm", () => {
  const ana: User = { name: "ana", role: "customer", full_name: "Ana Marin", policies: ["POL-2026-0042"] };

  it("reads 661,16 as 661.16", async () => {
    render(<NewClaimForm user={ana} />);
    await userEvent.type(screen.getByLabelText("Description of L1"), "Bumper");
    await userEvent.type(screen.getByLabelText("Net amount of L1"), "661,16");
    expect(screen.getByText("661.16 EUR")).toBeInTheDocument();
  });

  it("blocks the claim when a line's amount can't be read", async () => {
    render(<NewClaimForm user={ana} />);
    await userEvent.type(screen.getByLabelText("Description of L1"), "Bumper");
    await userEvent.type(screen.getByLabelText("Net amount of L1"), "661.16 EUR");
    expect(screen.getByRole("alert")).toHaveTextContent("L1");
    expect(screen.getByRole("button", { name: "Submit the claim" })).toBeDisabled();
  });

  // Staying on the form would make a second claim with the same photos at the next click.
  it("goes to the draft when the claim was made but could not be submitted", async () => {
    const create = vi.spyOn(api, "createClaim").mockResolvedValue({ id: "c1" } as Claim);
    vi.spyOn(api, "submit").mockRejectedValue(new ApiError(502, "Bad Gateway"));
    render(<NewClaimForm user={ana} />);
    await userEvent.click(screen.getByRole("button", { name: "Fill in Ana's example" }));
    await userEvent.click(screen.getByRole("button", { name: "Submit the claim" }));
    await waitFor(() => expect(window.location.hash).toBe("#/claims/c1"));
    expect(sessionStorage.getItem(draftProblem("c1"))).toBe("Not submitted: Bad Gateway");
    expect(create).toHaveBeenCalledTimes(1);
  });
});
