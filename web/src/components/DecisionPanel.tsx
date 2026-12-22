import { type FormEvent, useState } from "react";
import { api } from "../api";
import type { Claim, EstimateLine, Recommendation, User } from "../types";

const REASONS = ["wrong_clause", "missed_exclusion", "wrong_amount", "missing_fact", "other"];

type Action = "approve" | "change" | "reject";
// The same rule as the API: approving pays the agents' proposal, so it needs "covered".
// While the policy was in force a person may correct any other answer with a change (and
// a reason); a cancelled or unknown policy can only be rejected.
export function allowedActions(coverage: {
  answer?: string;
  policy_status?: string | null;
}): Action[] {
  if (coverage.policy_status !== "active") return ["reject"];
  if (coverage.answer === "covered") return ["approve", "change", "reject"];
  return ["change", "reject"];
}

// The action selected when the form opens. A claim that is not covered starts on "Reject":
// a change with no lines ticked pays the claim, so paying it must be a deliberate choice.
export function defaultAction(coverage: {
  answer?: string;
  policy_status?: string | null;
}): Action {
  return coverage.answer === "not_covered" ? "reject" : allowedActions(coverage)[0];
}

interface Props {
  claim: Claim;
  user: User;
  recommendation: Recommendation;
  estimate: EstimateLine[];
  opened: Set<string>;
  // Opens a quoted clause in the recommendation above (the same as clicking its title).
  onOpen?: (clauseNo: string) => void;
  onDone: () => void;
}

export function DecisionPanel({
  claim,
  user,
  recommendation,
  estimate,
  opened,
  onOpen,
  onDone,
}: Props) {
  const allowed = allowedActions(recommendation.coverage);
  const [action, setAction] = useState<Action>(defaultAction(recommendation.coverage));
  const [reasonCode, setReasonCode] = useState("");
  const [reason, setReason] = useState("");
  const proposed = recommendation.coverage.removed_items?.map((i) => i.line_id) ?? [];
  const [removed, setRemoved] = useState<string[]>(proposed);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (user.role !== "handler" && user.role !== "team_lead") {
    return (
      <p className="card">Waiting for a {recommendation.decided_by_role.replace("_", " ")}.</p>
    );
  }
  if (recommendation.decided_by_role === "team_lead" && user.role !== "team_lead") {
    return <p className="card">This claim is above 5,000 EUR: a team lead decides it.</p>;
  }

  const cited = recommendation.coverage.citations?.map((c) => c.clause_id) ?? [];
  const unread = cited.filter((c) => !opened.has(c));
  const needsReason = action !== "approve";
  const blocked =
    busy ||
    (action === "approve" && unread.length > 0) ||
    (needsReason && (!reasonCode || !reason));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api.decide(claim.id, {
        recommendation_version: recommendation.version,
        action,
        ...(needsReason ? { reason_code: reasonCode, reason } : {}),
        ...(action === "change" ? { removed_line_ids: removed } : {}),
      });
      onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const toggle = (id: string) =>
    setRemoved(removed.includes(id) ? removed.filter((r) => r !== id) : [...removed, id]);

  return (
    <form className="card decision" onSubmit={submit}>
      <h2>Your decision</h2>
      <fieldset>
        <legend>Action</legend>
        {allowed.map((a) => (
          <label key={a} className="inline">
            <input
              type="radio"
              name="action"
              value={a}
              checked={action === a}
              onChange={() => setAction(a)}
            />{" "}
            {a === "approve" ? "Approve as proposed" : a === "change" ? "Change lines" : "Reject"}
          </label>
        ))}
      </fieldset>

      {action === "change" && (
        <fieldset>
          <legend>Lines not paid (the amount is recalculated by code)</legend>
          {estimate.map((line) => (
            <label key={line.line_id} className="inline">
              <input
                type="checkbox"
                checked={removed.includes(line.line_id)}
                onChange={() => toggle(line.line_id)}
              />{" "}
              {line.line_id} {line.description}
            </label>
          ))}
        </fieldset>
      )}

      {needsReason && (
        <>
          <label>
            Reason code
            <select required value={reasonCode} onChange={(e) => setReasonCode(e.target.value)}>
              <option value="">Choose...</option>
              {REASONS.map((r) => (
                <option key={r} value={r}>
                  {r.replace("_", " ")}
                </option>
              ))}
            </select>
          </label>
          <label>
            Reason (shown in the letter for a rejection)
            <textarea
              required
              rows={3}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
        </>
      )}

      {error && <p className="error">{error}</p>}
      <div className="confirm-row">
        <button type="submit" disabled={blocked}>
          {busy ? "Sending..." : "Confirm decision"}
        </button>
        {/* The rule stays (every quoted clause must be read before approving), but the
            reason the button is grey sits right beside it, with one click per clause. */}
        {action === "approve" && unread.length > 0 && (
          <span className="hint" role="status">
            To approve, open the quoted clauses first:{" "}
            {unread.map((no) => (
              <button
                key={no}
                type="button"
                className="link"
                onClick={() => {
                  onOpen?.(no);
                  document.getElementById(`clause-${no}`)?.scrollIntoView({ block: "center" });
                }}
              >
                Open {no}
              </button>
            ))}
          </span>
        )}
      </div>
    </form>
  );
}
