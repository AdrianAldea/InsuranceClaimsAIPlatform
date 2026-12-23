import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import type { User } from "../types";
import { NewClaimForm } from "./NewClaimForm";

afterEach(cleanup);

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
});
