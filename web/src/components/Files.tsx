import { useState } from "react";
import { api } from "../api";
import { words } from "../helpers";
import { useAction } from "../hooks";
import type { DocumentType, FileInfo } from "../types";

const kilobytes = (bytes: number) => `${Math.ceil(bytes / 1024)} KB`;

// Which program read the file, for staff.
const READER: Record<string, string> = {
  pdfplumber: "digital text",
  docling: "scan, read by Docling",
  "photo agent": "described by the photo agent",
};
const FOUND: Record<string, string> = {
  hidden_text: "Text that nobody can see",
  pattern: "Text that gives orders to the software",
  classifier: "Text that seems to give orders to the software",
};

// The files uploaded for a claim. Staff open them to check what the agents read.
export function FileList({ claimId, files }: { claimId: string; files: FileInfo[] }) {
  const { error, run } = useAction();
  if (files.length === 0) return null;

  const open = async (file: FileInfo) => {
    const url = URL.createObjectURL(await api.getFile(claimId, file.id));
    window.open(url, "_blank", "noopener");
    // The new tab has loaded it by then; after that the browser may forget the file.
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  };

  return (
    <section className="card">
      <h2>Uploaded files</h2>
      {error && <p className="error">The file can't be opened: {error}</p>}
      <ul className="plain">
        {files.map((f) => (
          <li key={f.id}>
            <button type="button" className="link" onClick={() => void run(() => open(f))}>
              {f.file_name}
            </button>{" "}
            <span className="muted">
              {words(f.kind)}, {f.page_count} page(s), {kilobytes(f.size_bytes)}
              {f.read_by && `, ${READER[f.read_by] ?? f.read_by}`}
            </span>
            {f.read_status === "failed" && f.kind !== "photos" && (
              <p className="hint">Not read: {f.read_note}</p>
            )}
            {f.warnings?.map((w) => (
              <p key={w.quote} className="error">
                {FOUND[w.found_by] ?? w.found_by}: “{w.quote}”
              </p>
            ))}
          </li>
        ))}
      </ul>
    </section>
  );
}

export const PDF_OR_PHOTO = "application/pdf,image/jpeg,image/png";

// A file picker with the kind of document. The API checks the file (5 MB, 20 pages) and reads
// a digital repair estimate at once; scans and photos are read after the claim is sent.
export function UploadFiles({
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

  const upload = async (files: File[]) => {
    if (files.length === 0) return;
    setBusy(true);
    setMessage("");
    const done: string[] = [];
    try {
      for (const file of files) done.push((await api.uploadFile(claimId, kind, file)).file_name);
      setMessage(`Uploaded: ${done.join(", ")}.`);
    } catch (e) {
      const name = files[done.length].name;
      setMessage(`Not uploaded: ${name}: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
    if (done.length > 0) onUploaded();
  };

  return (
    <div className="upload">
      <label className="inline">
        Upload a PDF, a scan or photos{" "}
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
        multiple
        accept={kind === "photos" ? "image/jpeg,image/png" : PDF_OR_PHOTO}
        aria-label="File"
        disabled={busy}
        onChange={(e) => {
          void upload([...(e.target.files ?? [])]);
          e.target.value = "";
        }}
      />
      {busy && <p className="muted">Uploading...</p>}
      {message && <p className={message.startsWith("Not") ? "error" : "muted"}>{message}</p>}
    </div>
  );
}
