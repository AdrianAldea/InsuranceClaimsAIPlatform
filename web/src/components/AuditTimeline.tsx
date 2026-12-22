import type { AuditEvent } from "../types";

export function AuditTimeline({ events }: { events: AuditEvent[] }) {
  return (
    <section className="card">
      <h2>History</h2>
      <ol className="timeline">
        {events.map((e) => (
          <li key={e.id}>
            <time>{new Date(e.created_at).toLocaleTimeString()}</time> <strong>{e.action}</strong>{" "}
            <span className="muted">by {e.actor}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}
