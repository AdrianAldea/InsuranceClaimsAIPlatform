import { useState } from "react";
import { api } from "../api";
import type { AuditEvent, User } from "../types";

// The worker gave up after 3 attempts (for example, the model was not running). A handler
// or team lead fixes the cause, then runs the claim again from its last finished step.
export function RetryPanel({
  claimId,
  user,
  audit,
  onDone,
}: {
  claimId: string;
  user: User;
  audit: AuditEvent[];
  onDone: () => void;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const last = [...audit].reverse().find((e) => e.action === "needs_attention");
  const cause = typeof last?.detail.error === "string" ? last.detail.error : "unknown error";
  const canRetry = user.role === "handler" || user.role === "team_lead";

  const retry = async () => {
    setBusy(true);
    setError("");
    try {
      await api.retry(claimId);
      onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card decision">
      <h2>The agents stopped on this claim</h2>
      <p>
        Last error: <code>{cause}</code>
      </p>
      <p className="muted">Check that the model (Ollama) is running, then run the claim again.</p>
      {error && <p className="error">{error}</p>}
      {canRetry && (
        <button type="button" disabled={busy} onClick={() => void retry()}>
          {busy ? "Sending..." : "Run again"}
        </button>
      )}
    </section>
  );
}
