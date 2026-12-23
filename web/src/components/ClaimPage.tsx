import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "../api";
import { useClaimEvents } from "../hooks";
import type {
  AgentRun,
  AuditEvent,
  Claim,
  EstimateLine,
  Fact,
  FileInfo,
  Recommendation,
  Source,
  User,
} from "../types";
import { isStaff } from "../users";
import { AgentRuns } from "./AgentRuns";
import { AuditTimeline } from "./AuditTimeline";
import { CustomerView } from "./CustomerView";
import { DecisionPanel } from "./DecisionPanel";
import { DocumentFacts } from "./DocumentFacts";
import { EstimateTable } from "./EstimateTable";
import { FileList } from "./Files";
import { Photos } from "./Photos";
import { RecommendationView } from "./RecommendationView";
import { RetryPanel } from "./RetryPanel";
import { SourceViewer } from "./SourceViewer";
import { SpecialistPanel } from "./SpecialistPanel";
import { StatusBadge } from "./StatusBadge";

export interface ClaimData {
  claim: Claim;
  estimate: EstimateLine[];
  recommendation: Recommendation | null;
  audit: AuditEvent[];
  files: FileInfo[];
  runs: AgentRun[];
  facts: Fact[];
}

export function ClaimPage({ id, user }: { id: string; user: User }) {
  const [data, setData] = useState<ClaimData | null>(null);
  const [error, setError] = useState("");
  // Cited clauses the handler has opened. Approving needs all of them (plan: "Handlers
  // must open the quoted clauses before they can approve").
  const [opened, setOpened] = useState<Set<string>>(new Set());
  // The page of a document that is open on top of the claim, with what is marked on it.
  const [shown, setShown] = useState<{ source: Source; title: string } | null>(null);
  const show = (source: Source, title: string) => setShown({ source, title });
  const open = useCallback((no: string) => setOpened((s) => new Set(s).add(no)), []);

  const load = useCallback(async () => {
    try {
      const [claim, estimate, files] = await Promise.all([
        api.getClaim(id),
        api.getEstimate(id),
        api.listFiles(id),
      ]);
      if (!isStaff(user)) {
        // Customers get no audit, recommendation or model calls: the API refuses them (403).
        setData({ claim, estimate, files, audit: [], runs: [], facts: [], recommendation: null });
        setError("");
        return;
      }
      const [audit, runs, facts] = await Promise.all([
        api.getAudit(id),
        api.getAgentRuns(id),
        api.getFacts(id),
      ]);
      // A recommendation exists once the agents reached a person; skip the request before.
      const assessed = audit.some((e) => e.action === "recommendation");
      const recommendation = assessed
        ? await api.getRecommendation(id).catch((e) => {
            if (e instanceof ApiError && e.status === 404) return null;
            throw e;
          })
        : null;
      setData({ claim, estimate, files, audit, runs, facts, recommendation });
      setError(""); // an earlier load may have failed while the API was away
    } catch (e) {
      setError((e as Error).message);
    }
  }, [id, user]);

  useEffect(() => {
    void load();
  }, [load]);
  useClaimEvents(id, () => void load());

  if (!data) return error ? <p className="error">{error}</p> : <p>Loading...</p>;
  const { claim, estimate, recommendation, audit, files, runs, facts } = data;

  // A failed refresh is a line above the page, not instead of it: a half-written decision
  // or answer must not disappear because the API was away for a moment.
  const refreshError = error && <p className="error">Could not refresh this claim: {error}</p>;

  if (!isStaff(user)) {
    return (
      <>
        {refreshError}
        <CustomerView data={data} onChange={load} />
      </>
    );
  }

  const removed = new Set(
    recommendation?.payout?.removed_line_ids ??
      recommendation?.coverage.removed_items?.map((i) => i.line_id) ??
      [],
  );
  return (
    <article>
      {refreshError}
      <p>
        <a href="#/">← All claims</a>
      </p>
      <div className="row">
        <h1>{claim.reference}</h1>
        <StatusBadge status={claim.status ?? "draft"} />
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
      <FileList claimId={claim.id} files={files} />
      <Photos claimId={claim.id} files={files} onShow={show} />
      <DocumentFacts facts={facts} files={files} onShow={show} />
      <EstimateTable lines={estimate} removed={removed} onShow={show} />
      {recommendation && (
        <RecommendationView recommendation={recommendation} opened={opened} onOpen={open} />
      )}
      {claim.status === "needs_attention" && (
        <RetryPanel claim={claim} user={user} onDone={load} />
      )}
      {claim.status === "with_specialist" && user.role === "specialist" && (
        <SpecialistPanel claim={claim} onDone={load} />
      )}
      {claim.status === "ready_for_decision" && recommendation && (
        <DecisionPanel
          claim={claim}
          user={user}
          recommendation={recommendation}
          estimate={estimate}
          opened={opened}
          onOpen={open}
          onDone={load}
        />
      )}
      {claim.decision_letter && (
        <section className="card">
          <h2>Decision letter</h2>
          <pre className="letter">{claim.decision_letter}</pre>
        </section>
      )}
      <AgentRuns runs={runs} />
      <AuditTimeline events={audit} />
      {shown && <SourceViewer claimId={claim.id} {...shown} onClose={() => setShown(null)} />}
    </article>
  );
}
