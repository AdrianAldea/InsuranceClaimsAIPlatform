import { type FormEvent, useState } from "react";
import { api } from "../api";
import type { Claim, User } from "../types";

export function SpecialistPanel({ claim, user, onDone }: { claim: Claim; user: User; onDone: () => void }) {
  const [finding, setFinding] = useState<"clear" | "suspicious">("clear");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    try {
      await api.specialist(claim.id, user.name, finding, notes);
      onDone();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <form className="card decision" onSubmit={submit}>
      <h2>Fraud review</h2>
      <p className="muted">Your finding goes to the handler. It never rejects a claim alone.</p>
      <label className="inline">
        <input type="radio" checked={finding === "clear"} onChange={() => setFinding("clear")} />{" "}
        Nothing suspicious
      </label>
      <label className="inline">
        <input
          type="radio"
          checked={finding === "suspicious"}
          onChange={() => setFinding("suspicious")}
        />{" "}
        Suspicious
      </label>
      <label>
        Notes
        <textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
      </label>
      {error && <p className="error">{error}</p>}
      <button type="submit">Send finding</button>
    </form>
  );
}
