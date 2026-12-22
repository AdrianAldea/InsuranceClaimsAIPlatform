import { type FormEvent, useState } from "react";
import { api } from "../api";
import { useAction } from "../hooks";
import type { Claim } from "../types";

export function SpecialistPanel({ claim, onDone }: { claim: Claim; onDone: () => void }) {
  const [finding, setFinding] = useState<"clear" | "suspicious">("clear");
  const [notes, setNotes] = useState("");
  const { busy, error, run } = useAction();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      await api.specialist(claim.id, finding, notes);
      onDone();
    });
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
      <button type="submit" disabled={busy}>
        {busy ? "Sending..." : "Send finding"}
      </button>
    </form>
  );
}
