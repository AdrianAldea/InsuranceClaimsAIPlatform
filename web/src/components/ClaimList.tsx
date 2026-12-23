import { useEffect, useState } from "react";
import { api } from "../api";
import type { Claim, ClaimStatus, Role, User } from "../types";
import { isStaff } from "../users";
import { StatusBadge } from "./StatusBadge";

// Which claims each role works on first.
const MINE: Record<Role, ClaimStatus[]> = {
  customer: [],
  handler: ["ready_for_decision", "needs_attention"],
  team_lead: ["ready_for_decision"],
  specialist: ["with_specialist"],
};

export function ClaimList({ user }: { user: User }) {
  const [claims, setClaims] = useState<Claim[] | null>(null); // null: not loaded yet
  const [error, setError] = useState("");
  const [onlyMine, setOnlyMine] = useState(false);

  useEffect(() => {
    let stop = false;
    const load = () =>
      api
        .listClaims()
        .then((all) => {
          if (stop) return;
          setClaims(all);
          setError(""); // an earlier try may have failed while the API was away
        })
        .catch((e: Error) => !stop && setError(e.message));
    load();
    const timer = setInterval(load, 5000); // the list refreshes; a claim page is live
    return () => {
      stop = true;
      clearInterval(timer);
    };
  }, []);

  const staff = isStaff(user);
  // The API returns only a customer's own claims, so there is nothing to filter for them.
  const shown = onlyMine
    ? claims?.filter((c) => c.status && MINE[user.role].includes(c.status))
    : claims;

  return (
    <section>
      <div className="row">
        <h1>{staff ? "Claims" : "My claims"}</h1>
        {staff ? (
          <label className="toggle">
            <input
              type="checkbox"
              checked={onlyMine}
              onChange={(e) => setOnlyMine(e.target.checked)}
            />{" "}
            Only claims waiting for me
          </label>
        ) : (
          <a className="button" href="#/new">
            Report a claim
          </a>
        )}
      </div>
      {error && <p className="error">Could not load claims: {error}</p>}
      {!shown ? (
        !error && <p>Loading...</p>
      ) : shown.length === 0 ? (
        <p>No claims yet.</p>
      ) : (
        <table className="claims">
          <thead>
            <tr>
              <th>Claim</th>
              <th>Status</th>
              <th className="policy">Policy</th>
              <th>Incident</th>
              <th className="num">Claimed</th>
              <th className="num">Approved</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((c) => (
              <tr key={c.id}>
                <td>
                  <a href={`#/claims/${c.id}`}>{c.reference}</a>
                </td>
                <td>{staff ? <StatusBadge status={c.status ?? "draft"} /> : c.customer_status}</td>
                <td className="policy">{c.policy_number}</td>
                <td>{c.incident_date}</td>
                <td className="num">{c.amount_claimed}</td>
                <td className="num">{c.amount_approved ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
