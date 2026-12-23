import { api } from "../api";
import { useAction } from "../hooks";
import type { Claim, User } from "../types";

// The worker gave up after 3 attempts (for example, the model was not running). A handler
// or team lead fixes the cause, then runs the claim again from its last finished step.
export function RetryPanel({
  claim,
  user,
  onDone,
}: {
  claim: Claim;
  user: User;
  onDone: () => void;
}) {
  const { busy, error, run } = useAction();
  const canRetry = user.role === "handler" || user.role === "team_lead";

  const retry = async () => {
    await api.retry(claim.id);
    onDone();
  };

  return (
    <section className="card decision">
      <h2>The agents stopped on this claim</h2>
      <p>
        Last error: <code>{claim.last_error ?? "unknown error"}</code>
      </p>
      <p className="muted">
        Put right what the error names (for example, start the model again), then run the claim again.
      </p>
      {error && <p className="error">{error}</p>}
      {canRetry && (
        <button type="button" disabled={busy} onClick={() => void run(retry)}>
          {busy ? "Sending..." : "Run again"}
        </button>
      )}
    </section>
  );
}
