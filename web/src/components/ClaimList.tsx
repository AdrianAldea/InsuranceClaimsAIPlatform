import { useEffect, useState } from "react";
import { api } from "../api";
import type { Claim, User } from "../types";
import { isStaff } from "../users";
import { StatusBadge } from "./StatusBadge";

// Which claims each role works on first.
const MINE: Record<string, string[]> = {
  handler: ["ready_for_decision", "needs_attention"],
  team_lead: ["ready_for_decision"],
  specialist: ["with_specialist"],
};

export function ClaimList({ user }: { user: User }) {
  const [claims, setClaims] = useState<Claim[]>([]);
  const [error, setError] = useState("");
  const [onlyMine, setOnlyMine] = useState(false);

  useEffect(() => {
    let stop = false;
    const load = () =>
      api
        .listClaims()
        .then((all) => !stop && setClaims(all))
        .catch((e: Error) => !stop && setError(e.message));
    load();
    const timer = setInterval(load, 5000); // the list refreshes; a claim page is live
    return () => {
      stop = true;
      clearInterval(timer);
    };
  }, []);

  const staff = isStaff(user);
  let shown = staff ? claims : claims.filter((c) => user.policies?.includes(c.policy_number));
  if (staff && onlyMine)
    shown = shown.filter((c) => c.status !== undefined && MINE[user.role]?.includes(c.status));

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
      {shown.length === 0 ? (
        <p>No claims yet.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Claim</th>
              <th>Status</th>
              <th>Policy</th>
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
                <td>{c.policy_number}</td>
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
