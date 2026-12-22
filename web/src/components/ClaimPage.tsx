import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "../api";
import { useClaimEvents } from "../hooks";
import type { AuditEvent, Claim, EstimateLine, Recommendation, User } from "../types";
import { isStaff } from "../users";
import { AuditTimeline } from "./AuditTimeline";
import { CustomerView } from "./CustomerView";
import { DecisionPanel } from "./DecisionPanel";
import { EstimateTable } from "./EstimateTable";
import { RecommendationView } from "./RecommendationView";
import { SpecialistPanel } from "./SpecialistPanel";
import { StatusBadge } from "./StatusBadge";

export interface ClaimData {
  claim: Claim;
  estimate: EstimateLine[];
  recommendation: Recommendation | null;
  audit: AuditEvent[];
}

export function ClaimPage({ id, user }: { id: string; user: User }) {
  const [data, setData] = useState<ClaimData | null>(null);
  const [error, setError] = useState("");
  // Cited clauses the handler has opened. Approving needs all of them (plan: "Handlers
  // must open the quoted clauses before they can approve").
  const [opened, setOpened] = useState<Set<string>>(new Set());
  const open = useCallback((no: string) => setOpened((s) => new Set(s).add(no)), []);

  const load = useCallback(async () => {
    try {
      const [claim, estimate, audit] = await Promise.all([
        api.getClaim(id),
        api.getEstimate(id),
        api.getAudit(id),
      ]);
      // A recommendation exists once the agents reached a person; skip the request before.
      const assessed = audit.some((e) => e.action === "recommendation");
      const recommendation = assessed
        ? await api.getRecommendation(id).catch((e) => {
            if (e instanceof ApiError && e.status === 404) return null;
            throw e;
          })
        : null;
      setData({ claim, estimate, audit, recommendation });
    } catch (e) {
      setError((e as Error).message);
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);
  useClaimEvents(id, () => void load());

  if (error) return <p className="error">{error}</p>;
  if (!data) return <p>Loading...</p>;
  const { claim, estimate, recommendation, audit } = data;

  if (!isStaff(user)) return <CustomerView data={data} onChange={load} />;

  const removed = new Set(
    recommendation?.payout?.removed_line_ids ??
      recommendation?.coverage.removed_items?.map((i) => i.line_id) ??
      [],
  );
  return (
    <article>
      <p>
        <a href="#/">← All claims</a>
      </p>
      <div className="row">
        <h1>{claim.reference}</h1>
        <StatusBadge status={claim.status} />
      </div>
      <dl className="facts">
        <dt>Policy</dt>
        <dd>{claim.policy_number}</dd>
        <dt>Incident date</dt>
        <dd>{claim.incident_date}</dd>
        <dt>Amount claimed</dt>
        <dd>{claim.amount_claimed} EUR</dd>
        <dt>Documents</dt>
        <dd>{claim.documents.join(", ") || "none"}</dd>
      </dl>
      <section className="card">
        <h2>Customer's description</h2>
        <p className="quote-box">{claim.description}</p>
      </section>
      <EstimateTable lines={estimate} removed={removed} />
      {recommendation && (
        <RecommendationView recommendation={recommendation} opened={opened} onOpen={open} />
      )}
      {claim.status === "with_specialist" && user.role === "specialist" && (
        <SpecialistPanel claim={claim} user={user} onDone={load} />
      )}
      {claim.status === "ready_for_decision" && recommendation && (
        <DecisionPanel
          claim={claim}
          user={user}
          recommendation={recommendation}
          estimate={estimate}
          opened={opened}
          onDone={load}
        />
      )}
      {claim.decision_letter && (
        <section className="card">
          <h2>Decision letter</h2>
          <pre className="letter">{claim.decision_letter}</pre>
        </section>
      )}
      <AuditTimeline events={audit} />
    </article>
  );
}
