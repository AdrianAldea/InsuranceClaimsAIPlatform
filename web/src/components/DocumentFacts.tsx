import { words } from "../helpers";
import type { Fact, FileInfo } from "../types";

// What the documents say. The document agent may only point at the text: code looked every
// quote up in the document, and that place opens here.
export function DocumentFacts({
  facts,
  files,
  onShow,
}: {
  facts: Fact[];
  files: FileInfo[];
  onShow: (fact: Fact, title: string) => void;
}) {
  if (facts.length === 0) return null;
  const kind = new Map(files.map((f) => [f.id, words(f.kind)]));
  return (
    <section className="card">
      <h2>Read from the documents</h2>
      <table>
        <thead>
          <tr>
            <th>Document</th>
            <th>Fact</th>
            <th>Value</th>
            <th>Source</th>
          </tr>
        </thead>
        <tbody>
          {facts.map((fact) => {
            const document = kind.get(fact.file_id) ?? "document";
            const title = `${document}, page ${fact.page}: ${words(fact.name)}`;
            return (
              <tr key={fact.id}>
                <td>{document}</td>
                <td>{words(fact.name)}</td>
                <td>{fact.value}</td>
                <td>
                  <button
                    type="button"
                    className="link"
                    aria-label={`Show ${words(fact.name)} in the ${document}`}
                    onClick={() => onShow(fact, title)}
                  >
                    “{fact.quote}”
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
