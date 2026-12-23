import { useEffect, useState } from "react";
import { api } from "../api";
import { type Clause, COVER_TYPES, type Recommendation } from "../types";

const ANSWER = { covered: "Covered", not_covered: "Not covered", unclear: "Unclear" };

// A wording never changes while the screen is open, so each one is asked for once. A failed
// request is forgotten, so the next claim page asks again.
const clauseCache = new Map<string, Promise<Clause[]>>();

function loadClauses(version: string): Promise<Clause[]> {
  let request = clauseCache.get(version);
  if (!request) {
    request = api.getClauses(version);
    clauseCache.set(version, request);
    request.catch(() => clauseCache.delete(version));
  }
  return request;
}

function useClauses(version: string | null | undefined) {
  const [clauses, setClauses] = useState<Clause[]>([]);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (version) loadClauses(version).then(setClauses, () => setFailed(true));
  }, [version]);
  return { clauses, failed };
}

// Shows the clause with the agent's quote highlighted, so the handler checks the quote in
// its context rather than trusting it.
export function Highlighted({ body, quote }: { body: string; quote: string }) {
  const at = body.toLowerCase().indexOf(quote.toLowerCase().replace(/\.$/, ""));
  if (at < 0) return <>{body}</>;
  const end = at + quote.replace(/\.$/, "").length;
  return (
    <>
      {body.slice(0, at)}
      <mark>{body.slice(at, end)}</mark>
      {body.slice(end)}
    </>
  );
}

interface Props {
  recommendation: Recommendation;
  opened: Set<string>;
  onOpen: (clauseNo: string) => void;
}

export function RecommendationView({ recommendation, opened, onOpen }: Props) {
  const { coverage, payout, fraud, problems } = recommendation;
  const { clauses, failed } = useClauses(coverage.wording_version);
  const byNo = new Map(clauses.map((c) => [c.clause_no, c]));

  return (
    <section className="card">
      <h2>
        Recommendation <span className="muted">version {recommendation.version}</span>
      </h2>
      <p>
        Coverage:{" "}
        <strong className={`answer-${coverage.answer}`}>
          {coverage.answer ? ANSWER[coverage.answer] : "not assessed"}
        </strong>
        {coverage.wording_version && (
          <span className="muted"> · wording {coverage.wording_version}</span>
        )}
        {coverage.passed_checks === false && <span className="error"> · checks failed</span>}
      </p>
      {coverage.passed_checks === false && (
        <p className="error">
          The agent's answer did not pass the checks in code. Don't rely on the text below; the
          open points say what is wrong.
        </p>
      )}
      {coverage.explanation && <p>{coverage.explanation}</p>}

      {coverage.citations && coverage.citations.length > 0 && (
        <>
          <h3>Quoted clauses</h3>
          {failed && (
            <p className="error">
              The clause text could not be loaded. Go back to the list and open the claim again.
            </p>
          )}
          <ul className="citations">
            {coverage.citations.map((c) => {
              const clause = byNo.get(c.clause_id);
              const isOpen = opened.has(c.clause_id);
              return (
                <li key={c.clause_id} id={`clause-${c.clause_id}`}>
                  <button
                    type="button"
                    className="link"
                    aria-expanded={isOpen}
                    onClick={() => onOpen(c.clause_id)}
                  >
                    {isOpen ? "▾" : "▸"} {c.clause_id} {clause?.title ?? ""}
                  </button>
                  <blockquote>“{c.quote}”</blockquote>
                  {isOpen && clause && (
                    <p className="clause">
                      <span className="muted">
                        {clause.section} · {clause.kind}
                      </span>
                      <br />
                      <Highlighted body={clause.body} quote={c.quote} />
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      )}

      {coverage.removed_items && coverage.removed_items.length > 0 && (
        <>
          <h3>Lines proposed as not covered</h3>
          <ul>
            {coverage.removed_items.map((i) => (
              <li key={i.line_id}>
                {i.line_id}: {i.reason} (clause {i.clause_id})
              </li>
            ))}
          </ul>
        </>
      )}

      {coverage.missing_information && coverage.missing_information.length > 0 && (
        <>
          <h3>Missing information</h3>
          <ul>
            {coverage.missing_information.map((m) => (
              <li key={m}>{m}</li>
            ))}
          </ul>
        </>
      )}

      <h3>Payout (calculated by code)</h3>
      {payout ? (
        <table className="sums">
          <tbody>
            {payout.cover_type && (
              <tr>
                <td>What happened</td>
                <td className="num">{COVER_TYPES[payout.cover_type]}</td>
              </tr>
            )}
            <tr>
              <td>Eligible lines</td>
              <td className="num">{payout.eligible_total}</td>
            </tr>
            <tr>
              <td>Not paid</td>
              <td className="num">{payout.removed_total}</td>
            </tr>
            <tr>
              <td>
                {payout.cover_type === "theft_of_parts" ? "Limit for stolen parts" : "Cover limit"}{" "}
                {payout.capped_at_limit && "(reached)"}
              </td>
              <td className="num">{payout.limit}</td>
            </tr>
            <tr>
              <td>Excess</td>
              <td className="num">−{payout.excess_applied}</td>
            </tr>
            <tr className="total">
              <td>Proposed payout</td>
              <td className="num">{payout.amount} EUR</td>
            </tr>
          </tbody>
        </table>
      ) : (
        <p>No amount proposed: the person deciding sets the outcome.</p>
      )}

      <h3>Fraud score</h3>
      <p>
        {typeof fraud.score === "number" ? fraud.score.toFixed(2) : "No score"}
        {(fraud.reasons?.length ?? 0) > 0 && (
          <span className="muted"> · {fraud.reasons?.join("; ")}</span>
        )}
      </p>
      {typeof fraud.threshold === "number" && (
        <p className="muted">
          A fraud specialist looks first from {fraud.threshold.toFixed(2)}.
          {fraud.model_version && ` Scored by ${fraud.model_version === "rules" ? "rules" : `model ${fraud.model_version}`}.`}
        </p>
      )}
      {fraud.specialist && (
        <p>
          Fraud specialist ({fraud.specialist.user ?? "specialist"}):{" "}
          <strong>{fraud.specialist.finding}</strong>
          {fraud.specialist.notes && <span> · {fraud.specialist.notes}</span>}
        </p>
      )}

      {problems.length > 0 && (
        <>
          <h3>Open points</h3>
          <ul className="problems">
            {problems.map((p, i) => (
              <li key={i}>
                <span className="muted">{p.source}:</span> {p.text}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
