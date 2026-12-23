import type { EstimateLine, Source } from "../types";

// `removed` is null for customers: they never see what the agents propose (only the letter).
// `onShow` opens the document where a line was read; a line that was typed in has none.
export function EstimateTable({
  lines,
  removed,
  onShow,
}: {
  lines: EstimateLine[];
  removed: Set<string> | null;
  onShow?: (source: Source, title: string) => void;
}) {
  const withSource = onShow && lines.some((line) => line.file_id && line.page);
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
              {withSource && <th>Source</th>}
              {removed && <th>Proposed</th>}
            </tr>
          </thead>
          <tbody>
            {lines.map((line) => (
              <tr key={line.line_id} className={removed?.has(line.line_id) ? "removed" : ""}>
                <td>{line.line_id}</td>
                <td>{line.description}</td>
                <td className="num">{line.net}</td>
                <td className="num">{line.vat}</td>
                {withSource && (
                  <td>
                    {line.file_id && line.page && (
                      <button
                        type="button"
                        className="link"
                        aria-label={`Show ${line.line_id} in the document`}
                        onClick={() =>
                          onShow(
                            { file_id: line.file_id!, page: line.page!, box: line.box },
                            `Repair estimate, page ${line.page}: ${line.line_id}`,
                          )
                        }
                      >
                        page {line.page}
                      </button>
                    )}
                  </td>
                )}
                {removed && <td>{removed.has(line.line_id) ? "Not paid" : "Paid"}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
