import { type FormEvent, useEffect, useState } from "react";
import { api } from "../api";
import { toggled, words } from "../helpers";
import { useAction } from "../hooks";
import { DOCUMENT_TYPES, type DocumentType } from "../types";
import type { ClaimData } from "./ClaimPage";
import { EstimateTable } from "./EstimateTable";
import { FileList, UploadFiles } from "./Files";

const NAMES: Record<string, string> = {
  police_report: "a police report",
  repair_estimate: "a repair estimate",
};

// What a customer sees: the customer-facing status only, never internal steps or scores.
export function CustomerView({ data, onChange }: { data: ClaimData; onChange: () => void }) {
  const { claim, estimate, files } = data;
  const [text, setText] = useState("");
  const [documents, setDocuments] = useState<DocumentType[]>([]);
  const { busy, error, run } = useAction();

  // The API sends the open question with the claim (CustomerClaimRead.question).
  const missing = claim.question ?? [];

  const send = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      await api.answer(claim.id, text, documents);
      setText("");
      setDocuments([]);
      onChange();
    });
  };

  return (
    <article>
      <p>
        <a href="#/">← My claims</a>
      </p>
      <h1>{claim.reference}</h1>
      <p className="status-line">{claim.customer_status}</p>
      <p className="quote-box">{claim.description}</p>
      <FileList claimId={claim.id} files={files} />
      {estimate.length > 0 && <EstimateTable lines={estimate} removed={null} />}
      {claim.customer_status === "Draft" && <DraftActions claimId={claim.id} onChange={onChange} />}

      {claim.question && (
        <form className="card decision" onSubmit={send}>
          <h2>We need something from you</h2>
          <p>Please send {missing.map((m) => NAMES[m] ?? words(m)).join(" and ")}.</p>
          <UploadFiles
            claimId={claim.id}
            kinds={["police_report", "repair_estimate", "photos", "other"]}
            onUploaded={onChange}
          />
          <fieldset>
            <legend>Documents you are sending now (tick the ones you send another way)</legend>
            {DOCUMENT_TYPES.map((doc) => (
              <label key={doc} className="inline">
                <input
                  type="checkbox"
                  checked={documents.includes(doc)}
                  onChange={() => setDocuments(toggled(documents, doc))}
                />{" "}
                {words(doc)}
              </label>
            ))}
          </fieldset>
          <label>
            Message
            <textarea required rows={3} value={text} onChange={(e) => setText(e.target.value)} />
          </label>
          {error && <p className="error">{error}</p>}
          <button type="submit" disabled={busy}>
            {busy ? "Sending..." : "Send"}
          </button>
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

// A draft whose file was refused, or that was never submitted: upload another file, submit it
// once it has an estimate, or delete it.
function DraftActions({ claimId, onChange }: { claimId: string; onChange: () => void }) {
  // The "Report a claim" form leaves its message here when the API refuses a file.
  const [refused] = useState(() => sessionStorage.getItem("uploadError"));
  useEffect(() => sessionStorage.removeItem("uploadError"), []);
  const { busy, error, run } = useAction(refused ? `The file was not accepted: ${refused}` : "");

  const submit = async () => {
    await api.submit(claimId);
    onChange();
  };
  const remove = async () => {
    await api.deleteDraft(claimId);
    window.location.hash = "#/";
  };
  return (
    <section className="card decision">
      <h2>This claim is a draft</h2>
      {error && <p className="error">{error}</p>}
      <UploadFiles
        claimId={claimId}
        kinds={["repair_estimate", "police_report", "photos", "other"]}
        onUploaded={onChange}
      />
      <div className="row">
        <button type="button" disabled={busy} onClick={() => void run(submit)}>
          Submit the claim
        </button>
        <button
          type="button"
          className="secondary"
          disabled={busy}
          onClick={() => void run(remove)}
        >
          Delete the draft
        </button>
      </div>
    </section>
  );
}
