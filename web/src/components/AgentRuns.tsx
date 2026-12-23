import { dollars, millionths } from "../helpers";
import type { AgentRun } from "../types";

// Every model call the agents made for this claim (table agent_run): which step, which
// model, how many tokens, how long and what it cost. The same numbers go to Langfuse when it
// is set up. A model on your own PC costs nothing per call, unless a price per hour is set.
export function AgentRuns({ runs }: { runs: AgentRun[] }) {
  if (runs.length === 0) return null;
  const total = (pick: (r: AgentRun) => number | null) =>
    runs.reduce((sum, r) => sum + (pick(r) ?? 0), 0);
  const known = runs.flatMap((r) => (r.cost_usd === null ? [] : [millionths(r.cost_usd)]));
  const cost = dollars(known.reduce((sum, c) => sum + c, 0));
  return (
    <section className="card">
      <h2>Model calls</h2>
      <table>
        <thead>
          <tr>
            <th>Step</th>
            <th>Model</th>
            <th className="num">Tokens in</th>
            <th className="num">Tokens out</th>
            <th className="num">Time</th>
            <th className="num">Cost</th>
            <th>Result</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((r, i) => (
            <tr key={i}>
              <td>{r.step}</td>
              <td>{r.model}</td>
              <td className="num">{r.input_tokens ?? "-"}</td>
              <td className="num">{r.output_tokens ?? "-"}</td>
              <td className="num">{(r.duration_ms / 1000).toFixed(1)} s</td>
              <td className="num">
                {r.cost_usd === null ? "not known" : dollars(millionths(r.cost_usd))}
              </td>
              <td>{r.ok ? "ok" : `failed: ${r.error ?? ""}`}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th colSpan={2}>Total</th>
            <th className="num">{total((r) => r.input_tokens)}</th>
            <th className="num">{total((r) => r.output_tokens)}</th>
            <th className="num">{(total((r) => r.duration_ms) / 1000).toFixed(1)} s</th>
            <th className="num">{known.length === runs.length ? cost : `at least ${cost}`}</th>
            <th />
          </tr>
        </tfoot>
      </table>
    </section>
  );
}
