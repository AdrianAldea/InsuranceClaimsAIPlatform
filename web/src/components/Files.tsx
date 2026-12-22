import { useState } from "react";
import { api } from "../api";
import { words } from "../helpers";
import type { DocumentType, FileInfo } from "../types";

const kilobytes = (bytes: number) => `${Math.ceil(bytes / 1024)} KB`;

// The PDFs uploaded for a claim. Staff open them to check what the agents read.
export function FileList({ claimId, files }: { claimId: string; files: FileInfo[] }) {
  if (files.length === 0) return null;
  return (
    <section className="card">
      <h2>Uploaded files</h2>
      <ul className="plain">
        {files.map((f) => (
          <li key={f.id}>
            <a href={api.fileUrl(claimId, f.id)} target="_blank" rel="noreferrer">
              {f.file_name}
            </a>{" "}
            <span className="muted">
              {words(f.kind)}, {f.page_count} page(s), {kilobytes(f.size_bytes)}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

// A PDF picker with its document type. The API checks the file (PDF only, 5 MB, 20 pages,
// readable text) and, for a repair estimate, reads the lines and checks them against the total.
export function UploadPdf({
  claimId,
  kinds,
  onUploaded,
}: {
  claimId: string;
  kinds: DocumentType[];
  onUploaded: () => void;
}) {
  const [kind, setKind] = useState<DocumentType>(kinds[0]);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const upload = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    setMessage("");
    try {
      const saved = await api.uploadFile(claimId, kind, file);
      setMessage(`${saved.file_name} uploaded (${saved.page_count} page(s)).`);
      onUploaded();
    } catch (e) {
      setMessage(`Not uploaded: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="upload">
      <label className="inline">
        Upload a PDF{" "}
        <select value={kind} onChange={(e) => setKind(e.target.value as DocumentType)}>
          {kinds.map((k) => (
            <option key={k} value={k}>
              {words(k)}
            </option>
          ))}
        </select>
      </label>{" "}
      <input
        type="file"
        accept="application/pdf"
        aria-label="PDF file"
        disabled={busy}
        onChange={(e) => {
          void upload(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
      {message && <p className={message.startsWith("Not") ? "error" : "muted"}>{message}</p>}
    </div>
  );
}
