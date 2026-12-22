// Regression tests for the screen problems found in the review of the first release.
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import type { Recommendation, User } from "../types";
import { NewClaimForm } from "./NewClaimForm";
import { RecommendationView } from "./RecommendationView";

afterEach(cleanup);

const incomplete: Recommendation = {
  version: 1,
  coverage: {},
  fraud: {}, // the claim was never assessed: documents still missing
  payout: null,
  problems: [{ source: "open_point", text: "Still missing after 2 questions: police_report" }],
  decided_by_role: "handler",
  created_at: "",
};

describe("RecommendationView", () => {
  it("shows a claim without a fraud score instead of a blank page", () => {
    render(<RecommendationView recommendation={incomplete} opened={new Set()} onOpen={() => {}} />);
    expect(screen.getByText("No score")).toBeInTheDocument();
    expect(screen.getByText(/Still missing/)).toBeInTheDocument();
  });

  it("shows the fraud specialist's finding to the person deciding", () => {
    const reviewed = {
      ...incomplete,
      fraud: {
        score: 0.55,
        reasons: ["3 claims"],
        specialist: { finding: "clear" as const, notes: "OK" },
      },
    };
    render(<RecommendationView recommendation={reviewed} opened={new Set()} onOpen={() => {}} />);
    expect(screen.getByText("clear")).toBeInTheDocument();
  });
});

describe("NewClaimForm", () => {
  const ana: User = { name: "ana", role: "customer", label: "Ana", policies: ["POL-2026-0042"] };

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
