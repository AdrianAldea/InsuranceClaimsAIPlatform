// The plan's rule: a handler must open the quoted clauses before approving.
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import type { Claim, Recommendation, User } from "../types";
import { DecisionPanel } from "./DecisionPanel";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const claim = { id: "c1", status: "ready_for_decision" } as Claim;
const handler: User = { name: "adrian", role: "handler", full_name: "Adrian Pop", policies: [] };
const recommendation: Recommendation = {
  version: 1,
  coverage: {
    answer: "covered",
    policy_status: "active",
    citations: [
      { clause_id: "4.2", quote: "caused by another vehicle" },
      { clause_id: "6.1", quote: "cosmetic work" },
    ],
    removed_items: [{ line_id: "L4", clause_id: "6.1", reason: "not damaged" }],
  },
  fraud: { score: 0, reasons: [] },
  payout: null,
  problems: [],
  decided_by_role: "handler",
  created_at: "",
};

function panel(opened: string[], user = handler, rec = recommendation) {
  return render(
    <DecisionPanel
      claim={claim}
      user={user}
      recommendation={rec}
      estimate={[]}
      opened={new Set(opened)}
      onDone={vi.fn()}
    />,
  );
}

describe("DecisionPanel", () => {
  it("blocks approval until every quoted clause was opened", () => {
    panel(["4.2"]);
    expect(screen.getByRole("button", { name: "Confirm decision" })).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent("6.1");
  });

  it("opens an unread clause from the hint next to the button", async () => {
    const onOpen = vi.fn();
    render(
      <DecisionPanel
        claim={claim}
        user={handler}
        recommendation={recommendation}
        estimate={[]}
        opened={new Set(["4.2"])}
        onOpen={onOpen}
        onDone={vi.fn()}
      />,
    );
    expect(screen.queryByRole("button", { name: "Open 4.2" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Open 6.1" }));
    expect(onOpen).toHaveBeenCalledWith("6.1");
  });

  it("allows approval once all quoted clauses were opened", () => {
    panel(["4.2", "6.1"]);
    expect(screen.getByRole("button", { name: "Confirm decision" })).toBeEnabled();
  });

  it("needs a reason code and a reason to reject", async () => {
    panel(["4.2", "6.1"]);
    await userEvent.click(screen.getByLabelText("Reject"));
    expect(screen.getByRole("button", { name: "Confirm decision" })).toBeDisabled();
  });

  it("offers Change and Reject, not Approve, and starts on Reject, when the claim is not covered", () => {
    const notCovered = { answer: "not_covered" as const, policy_status: "active" };
    panel([], handler, { ...recommendation, coverage: notCovered });
    expect(screen.queryByLabelText("Approve as proposed")).toBeNull();
    expect(screen.getByLabelText("Change lines")).not.toBeChecked();
    expect(screen.getByLabelText("Reject")).toBeChecked();
  });

  it("offers only Reject when the policy was cancelled", () => {
    const cancelled = { answer: "not_covered" as const, policy_status: "cancelled" };
    panel([], handler, { ...recommendation, coverage: cancelled });
    expect(screen.queryByLabelText("Change lines")).toBeNull();
    expect(screen.getByLabelText("Reject")).toBeChecked();
  });

  it("offers Change and Reject, not Approve, when coverage is unclear", () => {
    panel([], handler, {
      ...recommendation,
      coverage: { answer: "unclear", policy_status: "active" },
    });
    expect(screen.queryByLabelText("Approve as proposed")).toBeNull();
    expect(screen.getByLabelText("Change lines")).toBeChecked();
  });

  it("sends the corrected cover type with a change", async () => {
    const decide = vi.spyOn(api, "decide").mockResolvedValue(claim);
    const parked = { ...recommendation.coverage, cover_type: "parked" as const };
    panel([], handler, { ...recommendation, coverage: parked });
    await userEvent.click(screen.getByLabelText("Change lines"));
    const what = screen.getByLabelText(/What happened/);
    expect(what).toHaveValue("parked"); // starts on the agents' answer
    await userEvent.selectOptions(what, "Stolen parts (4.4)");
    await userEvent.selectOptions(screen.getByLabelText("Reason code"), "wrong_clause");
    await userEvent.type(screen.getByLabelText(/^Reason \(/), "The wheels were stolen.");
    await userEvent.click(screen.getByRole("button", { name: "Confirm decision" }));
    expect(decide).toHaveBeenCalledWith(
      "c1",
      expect.objectContaining({ action: "change", cover_type: "theft_of_parts" }),
    );
  });

  it("asks what happened when the agents named no cover type", async () => {
    panel([], handler, {
      ...recommendation,
      coverage: { answer: "unclear", cover_type: "none", policy_status: "active" },
    });
    await userEvent.selectOptions(screen.getByLabelText("Reason code"), "missing_fact");
    await userEvent.type(screen.getByLabelText(/^Reason \(/), "I called the customer.");
    expect(screen.getByRole("button", { name: "Confirm decision" })).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText(/What happened/), "collision");
    expect(screen.getByRole("button", { name: "Confirm decision" })).toBeEnabled();
  });

  it("does not fill in a cover type from an answer that failed the checks", () => {
    const refused = { answer: "unclear", cover_type: "collision", passed_checks: false } as const;
    panel([], handler, { ...recommendation, coverage: { ...refused, policy_status: "active" } });
    expect(screen.getByLabelText(/What happened/)).toHaveValue("");
  });

  it("sends claims above 5,000 EUR to a team lead", () => {
    panel(["4.2", "6.1"], handler, { ...recommendation, decided_by_role: "team_lead" });
    expect(screen.getByText(/a team lead decides it/)).toBeInTheDocument();
  });
});
