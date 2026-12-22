import type { AuditEvent } from "../types";

// Date and time: a claim can wait for days between two steps.
export function AuditTimeline({ events }: { events: AuditEvent[] }) {
  return (
    <section className="card">
      <h2>History</h2>
      <ol className="timeline">
        {events.map((e) => (
          <li key={e.id}>
            <time>{new Date(e.created_at).toLocaleString()}</time> <strong>{e.action}</strong>{" "}
            <span className="muted">by {e.actor}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}
