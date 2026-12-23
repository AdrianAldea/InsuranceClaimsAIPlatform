import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "../api";
import type { Recommendation } from "../types";
import { Highlighted, RecommendationView } from "./RecommendationView";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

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

  it("says from which score a specialist looks first, and which model scored", () => {
    const scored = {
      ...incomplete,
      fraud: { score: 0.12, reasons: [], threshold: 0.15, model_version: "ef17aba9" },
    };
    render(<RecommendationView recommendation={scored} opened={new Set()} onOpen={() => {}} />);
    expect(screen.getByText(/looks first from 0\.15\. Scored by model ef17aba9/)).toBeInTheDocument();
  });

  it("says so when the clause text cannot be loaded, and asks again on the next page", async () => {
    const clause = {
      clause_no: "4.2",
      title: "Parked",
      kind: "cover",
      section: "Part 4",
      body: "",
    };
    const getClauses = vi.spyOn(api, "getClauses");
    getClauses.mockRejectedValueOnce(new ApiError(502, "Bad Gateway")).mockResolvedValue([clause]);
    const cited: Recommendation = {
      ...incomplete,
      coverage: {
        wording_version: "COMP-2026",
        citations: [{ clause_id: "4.2", quote: "while your car is parked" }],
      },
    };
    const page = () => (
      <RecommendationView recommendation={cited} opened={new Set()} onOpen={() => {}} />
    );
    const first = render(page());
    expect(await screen.findByText(/clause text could not be loaded/)).toBeInTheDocument();
    first.unmount();
    render(page());
    expect(await screen.findByRole("button", { name: /4\.2 Parked/ })).toBeInTheDocument();
    expect(screen.queryByText(/could not be loaded/)).toBeNull();
  });
});

describe("Highlighted", () => {
  it("marks the quote inside the clause, ignoring case", () => {
    const { container } = render(
      <Highlighted body="We pay for Damage caused." quote="damage caused" />,
    );
    expect(container.querySelector("mark")?.textContent).toBe("Damage caused");
  });
});
