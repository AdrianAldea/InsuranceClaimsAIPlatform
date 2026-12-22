import { type FormEvent, useState } from "react";
import { api } from "../api";
import { DOCUMENT_TYPES, type DocumentType } from "../types";
import type { ClaimData } from "./ClaimPage";
import { EstimateTable } from "./EstimateTable";
import { FileList, UploadPdf } from "./Files";

const NAMES: Record<string, string> = {
  police_report: "a police report",
  repair_estimate: "a repair estimate",
};

// What a customer sees: the customer-facing status only, never internal steps or scores.
export function CustomerView({ data, onChange }: { data: ClaimData; onChange: () => void }) {
  const { claim, estimate, files } = data;
  const [text, setText] = useState("");
  const [documents, setDocuments] = useState<DocumentType[]>([]);
  const [error, setError] = useState("");

  // The API sends the open question with the claim (CustomerClaimRead.question).
  const missing = claim.question ?? [];

  const send = async (event: FormEvent) => {
    event.preventDefault();
    try {
      await api.answer(claim.id, text, documents);
      setText("");
      setDocuments([]);
      onChange();
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const toggle = (doc: DocumentType) =>
    setDocuments(
      documents.includes(doc) ? documents.filter((d) => d !== doc) : [...documents, doc],
    );

  return (
    <article>
      <p>
        <a href="#/">← My claims</a>
      </p>
      <h1>{claim.reference}</h1>
      <p className="status-line">{claim.customer_status}</p>
      <p className="quote-box">{claim.description}</p>
      <FileList claimId={claim.id} files={files} />
      {estimate.length > 0 && <EstimateTable lines={estimate} removed={new Set()} />}

      {claim.question && (
        <form className="card decision" onSubmit={send}>
          <h2>We need something from you</h2>
          <p>Please send {missing.map((m) => NAMES[m] ?? m.replace("_", " ")).join(" and ")}.</p>
          <UploadPdf
            claimId={claim.id}
            kinds={["police_report", "repair_estimate", "other"]}
            onUploaded={onChange}
          />
          <fieldset>
            <legend>Documents you are sending now (tick the ones you send another way)</legend>
            {DOCUMENT_TYPES.map((doc) => (
              <label key={doc} className="inline">
                <input
                  type="checkbox"
                  checked={documents.includes(doc)}
                  onChange={() => toggle(doc)}
                />{" "}
                {doc.replace("_", " ")}
              </label>
            ))}
          </fieldset>
          <label>
            Message
            <textarea required rows={3} value={text} onChange={(e) => setText(e.target.value)} />
          </label>
          {error && <p className="error">{error}</p>}
          <button type="submit">Send</button>
        </form>
      )}

      {claim.decision_letter && (
        <section className="card">
          <h2>Your letter</h2>
          <pre className="letter">{claim.decision_letter}</pre>
        </section>
      )}
    </article>
  );
}
