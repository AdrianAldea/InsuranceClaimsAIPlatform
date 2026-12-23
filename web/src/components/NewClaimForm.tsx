import { type FormEvent, useState } from "react";
import { api } from "../api";
import { amount, cents, draftProblem, euros, isAmount, toggled, words } from "../helpers";
import { DOCUMENT_TYPES, type DocumentType, type User } from "../types";
import { PDF_OR_PHOTO } from "./Files";

interface Line {
  line_id: string;
  description: string;
  net: string;
  vat: string;
}

const ANA_EXAMPLE = {
  incident_date: "2026-11-14",
  description:
    "My car was parked outside my block on Saturday night. In the morning the rear bumper " +
    "was smashed and the paint scratched. Whoever hit it drove off without leaving a note.",
  documents: ["repair_estimate", "photos"] as DocumentType[],
  lines: [
    { line_id: "L1", description: "Replace rear bumper", net: "661.16", vat: "138.84" },
    { line_id: "L2", description: "Paint rear bumper", net: "495.87", vat: "104.13" },
    { line_id: "L3", description: "Labour for bumper replacement", net: "165.29", vat: "34.71" },
    { line_id: "L4", description: "Polish front left door", net: "198.35", vat: "41.65" },
  ],
};

export function NewClaimForm({ user }: { user: User }) {
  const policies = user.policies;
  const [policy, setPolicy] = useState(policies[0] ?? "");
  const [date, setDate] = useState("");
  const [description, setDescription] = useState("");
  const [documents, setDocuments] = useState<DocumentType[]>([]);
  const [lines, setLines] = useState<Line[]>([
    { line_id: "L1", description: "", net: "", vat: "" },
  ]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // Optional files. With an estimate file the lines are read from it, not typed in.
  const [estimateFile, setEstimateFile] = useState<File | null>(null);
  const [policeFile, setPoliceFile] = useState<File | null>(null);
  const [photos, setPhotos] = useState<File[]>([]);

  // A line with text but an amount we can't read is shown as an error and blocks the claim:
  // it is never dropped without a word.
  const started = lines.filter((l) => l.description || l.net || l.vat);
  const bad = started.filter(
    (l) => !l.description || !isAmount(l.net) || (l.vat !== "" && !isAmount(l.vat)),
  );
  const valid = started
    .filter((l) => !bad.includes(l))
    .map((l) => ({ ...l, net: amount(l.net), vat: l.vat ? amount(l.vat) : "0" }));
  const total = valid.reduce((sum, l) => sum + cents(l.net) + cents(l.vat), 0);

  const fillExample = () => {
    setDate(ANA_EXAMPLE.incident_date);
    setDescription(ANA_EXAMPLE.description);
    setDocuments(ANA_EXAMPLE.documents);
    setLines(ANA_EXAMPLE.lines);
  };
  const setLine = (i: number, field: keyof Line, value: string) =>
    setLines(lines.map((l, j) => (j === i ? { ...l, [field]: value } : l)));
  const addLine = () =>
    setLines([...lines, { line_id: `L${lines.length + 1}`, description: "", net: "", vat: "" }]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      // 1. A draft claim. 2. The files (the API reads a digital estimate at once; the agents
      // read scans and photos). 3. Submit, which starts the agents.
      const claim = await api.createClaim({
        policy_number: policy,
        incident_date: date,
        description,
        amount_claimed: estimateFile ? "0.00" : euros(total),
        documents,
        estimate: estimateFile ? [] : valid,
      });
      const files: [DocumentType, File][] = photos.map((photo) => ["photos", photo]);
      if (policeFile) files.unshift(["police_report", policeFile]);
      if (estimateFile) files.unshift(["repair_estimate", estimateFile]);
      // The draft exists now. Whatever goes wrong from here is shown on its page, where the
      // customer can upload another file, submit it or delete it. This form would make a
      // second claim for the same damage, with the same photos.
      const { refused } = await api.uploadFiles(claim.id, files);
      const problem =
        refused.length > 0
          ? `Not uploaded: ${refused.join(", ")}`
          : await api.submit(claim.id).then(
              () => "",
              (e: Error) => `Not submitted: ${e.message}`,
            );
      if (problem) sessionStorage.setItem(draftProblem(claim.id), problem);
      window.location.hash = `#/claims/${claim.id}`;
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <form className="card" onSubmit={submit}>
      <div className="row">
        <h1>Report a claim</h1>
        {policy === "POL-2026-0042" && (
          <button type="button" className="secondary" onClick={fillExample}>
            Fill in Ana's example
          </button>
        )}
      </div>
      <label>
        Policy
        <select value={policy} onChange={(e) => setPolicy(e.target.value)}>
          {policies.map((p) => (
            <option key={p}>{p}</option>
          ))}
        </select>
      </label>
      <label>
        Date of the incident
        <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
      </label>
      <label>
        What happened?
        <textarea
          required
          minLength={10}
          rows={4}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
      </label>
      <fieldset>
        <legend>Documents you are sending</legend>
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
      <fieldset>
        <legend>Files (optional): PDF, or a scan or photo of the document, up to 5 MB each</legend>
        <label>
          Repair estimate: the lines and the amount are read from it
          <input
            type="file"
            accept={PDF_OR_PHOTO}
            onChange={(e) => setEstimateFile(e.target.files?.[0] ?? null)}
          />
        </label>
        <label>
          Police report
          <input
            type="file"
            accept={PDF_OR_PHOTO}
            onChange={(e) => setPoliceFile(e.target.files?.[0] ?? null)}
          />
        </label>
        <label>
          Photos of the damage (JPEG or PNG, one or more)
          <input
            type="file"
            multiple
            accept="image/jpeg,image/png"
            onChange={(e) => setPhotos([...(e.target.files ?? [])])}
          />
        </label>
      </fieldset>
      {!estimateFile && (
        <fieldset>
          <legend>Repair estimate lines (amounts in EUR)</legend>
          <table>
            <thead>
              <tr>
                <th>Line</th>
                <th>Description</th>
                <th className="num">Net</th>
                <th className="num">VAT</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((line, i) => (
                <tr key={i}>
                  <td>{line.line_id}</td>
                  <td>
                    <input
                      aria-label={`Description of ${line.line_id}`}
                      value={line.description}
                      onChange={(e) => setLine(i, "description", e.target.value)}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={`Net amount of ${line.line_id}`}
                      inputMode="decimal"
                      value={line.net}
                      onChange={(e) => setLine(i, "net", e.target.value)}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={`VAT of ${line.line_id}`}
                      inputMode="decimal"
                      value={line.vat}
                      onChange={(e) => setLine(i, "vat", e.target.value)}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <button type="button" className="secondary" onClick={addLine}>
            Add a line
          </button>
          {bad.length > 0 && (
            <p className="error" role="alert">
              Check line {bad.map((l) => l.line_id).join(", ")}: it needs a description and amounts
              like 661.16.
            </p>
          )}
          <p>
            Amount claimed: <strong>{euros(total)} EUR</strong>
          </p>
        </fieldset>
      )}
      {error && <p className="error">{error}</p>}
      <button type="submit" disabled={busy || (!estimateFile && (total === 0 || bad.length > 0))}>
        {busy ? "Sending..." : "Submit the claim"}
      </button>
    </form>
  );
}
