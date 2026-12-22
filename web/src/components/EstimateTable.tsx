import type { EstimateLine } from "../types";

export function EstimateTable({ lines, removed }: { lines: EstimateLine[]; removed: Set<string> }) {
  return (
    <section className="card">
      <h2>Repair estimate</h2>
      {lines.length === 0 ? (
        <p>No estimate yet.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Line</th>
              <th>Description</th>
              <th className="num">Net</th>
              <th className="num">VAT</th>
              <th>Proposed</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((line) => (
              <tr key={line.line_id} className={removed.has(line.line_id) ? "removed" : ""}>
                <td>{line.line_id}</td>
                <td>{line.description}</td>
                <td className="num">{line.net}</td>
                <td className="num">{line.vat}</td>
                <td>{removed.has(line.line_id) ? "Not paid" : "Paid"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
