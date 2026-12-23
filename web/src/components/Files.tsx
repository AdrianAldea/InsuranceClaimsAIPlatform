import { useState } from "react";
import { api } from "../api";
import { words } from "../helpers";
import { useAction } from "../hooks";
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
            <FileLink claimId={claimId} file={f} />{" "}
            <span className="muted">
              {words(f.kind)}, {f.page_count} page(s), {kilobytes(f.size_bytes)}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

// Opens the file in a new tab. Not a plain <a href>: a link cannot send the access token, so
// the app fetches the file and shows the tab its own copy.
function FileLink({ claimId, file }: { claimId: string; file: FileInfo }) {
  const { busy, error, run } = useAction();
  const open = async () => {
    // During the click itself: a tab that opens later is blocked as a pop-up.
    const tab = window.open("", "_blank");
    try {
      const url = await api.fileUrl(claimId, file.id);
      if (tab) tab.location.href = url;
      setTimeout(() => URL.revokeObjectURL(url), 60_000); // the tab has loaded it by then
    } catch (e) {
      tab?.close();
      throw e;
    }
  };
  return (
    <>
      <button type="button" className="link" disabled={busy} onClick={() => void run(open)}>
        {file.file_name}
      </button>
      {error && <span className="error"> Could not open the file: {error}</span>}
    </>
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
