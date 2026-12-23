// The shapes the API returns. They mirror services/api/src/claims_api/schemas.py.
// Money is always a string ("1400.00"): it is shown, never calculated, in the browser.

export type ClaimStatus =
  | "draft"
  | "submitted"
  | "in_progress"
  | "waiting_for_customer"
  | "ready_for_decision"
  | "with_specialist"
  | "needs_attention"
  | "approved"
  | "rejected"
  | "withdrawn"
  | "closed";

export interface Claim {
  id: string;
  reference: string;
  status?: ClaimStatus; // staff only: customers never see the internal status
  customer_status: string;
  policy_number: string;
  incident_date: string;
  description: string;
  amount_claimed: string;
  documents: string[];
  amount_approved: string | null;
  decision_letter: string | null;
  question?: string[] | null; // what the workflow asked the customer for, while waiting
  last_error?: string | null; // staff only: why the worker gave up on the claim
  created_at: string;
  updated_at?: string;
}

export interface FileInfo {
  id: number;
  kind: string;
  file_name: string;
  content_type: string;
  size_bytes: number;
  page_count: number;
  sha256: string;
  read_status: "waiting" | "read" | "failed";
  read_note: string | null; // why it was not read
  created_at: string;
  // Staff only
  read_by?: string | null; // "pdfplumber", "docling" or "photo agent"
  taken_at?: string | null; // what the camera wrote in the photo
  warnings?: { found_by: string; quote: string }[]; // text that gives orders to the software
  photo?: PhotoFindings | null;
}

// What the photo agent saw. Code compares it with the estimate; see "Open points".
export interface PhotoFindings {
  shows_car: boolean;
  damaged_parts: string[];
  description: string; // empty when a second look did not confirm all of it
}

// Where something was read: a page of a file and a rectangle on it, as fractions of the
// page's width and height: [left, top, right, bottom].
export type Box = [number, number, number, number];
export interface Source {
  file_id: number;
  page: number;
  box: Box | null;
}

// Something a document says, with the words that say it.
export interface Fact extends Source {
  id: number;
  name: string;
  value: string;
  quote: string;
}

export interface AgentRun {
  step: string;
  model: string;
  input_tokens: number | null;
  output_tokens: number | null;
  duration_ms: number;
  ok: boolean;
  error: string | null;
  cost_usd: string | null; // null: the price of this model is not known
  created_at: string;
}

export interface EstimateLine {
  line_id: string;
  description: string;
  net: string;
  vat: string;
  betterment: string;
  // Empty for a line that was typed in
  file_id: number | null;
  page: number | null;
  box: Box | null;
}

export interface Citation {
  clause_id: string;
  quote: string;
}

export interface RemovedItem {
  line_id: string;
  clause_id: string;
  reason: string;
}

// What happened to the car. It sets the limit and the excess of the payout; the rules are in
// services/worker/src/claims_worker/rules/cover_types.py.
export const COVER_TYPES = {
  collision: "Collision, impact or overturn (4.1)",
  parked: "Hit while parked (4.2)",
  weather: "Hail, storm or flood (4.3)",
  theft_of_parts: "Stolen parts (4.4)",
  glass_repair: "Glass repaired (5.3)",
  glass_replacement: "Glass replaced (5.3)",
} as const;
export type CoverType = keyof typeof COVER_TYPES;

export interface Coverage {
  answer?: "covered" | "not_covered" | "unclear";
  cover_type?: CoverType | "none"; // not there in an assessment from before 23 December 2026
  explanation?: string;
  citations?: Citation[];
  removed_items?: RemovedItem[];
  missing_information?: string[];
  passed_checks?: boolean;
  prompt_version?: string;
  wording_version?: string | null;
  policy_status?: string | null; // "active", "cancelled", ...
  clauses?: { clause_no: string; title: string; kind: string; found_by: string }[];
}

export interface Payout {
  amount: string;
  cover_type?: CoverType | null;
  eligible_total: string;
  removed_total: string;
  capped_at_limit: boolean;
  excess_applied: string;
  removed_line_ids: string[];
  limit: string;
  excess: string;
}

export interface Recommendation {
  version: number;
  coverage: Coverage;
  // Empty ({}) when the claim was never assessed (documents still missing after two questions).
  fraud: {
    score?: number | null;
    reasons?: string[];
    threshold?: number; // from this score a fraud specialist looks first
    model_version?: string; // "rules" for the hand-written rules
    specialist?: { user?: string; finding: "clear" | "suspicious"; notes?: string } | null;
  };
  payout: Payout | null;
  problems: { source: string; text: string }[];
  decided_by_role: "handler" | "team_lead";
  created_at: string;
}

export interface AuditEvent {
  id: number;
  actor: string;
  action: string;
  detail: Record<string, unknown>; // IDs, versions and codes: never what a person wrote
  created_at: string;
}

export interface Clause {
  clause_no: string;
  title: string;
  kind: string;
  section: string;
  body: string;
}

export type Role = "customer" | "handler" | "team_lead" | "specialist";

export interface User {
  name: string; // the user name: "ana"
  full_name: string; // "Ana Marin"
  role: Role;
  policies: string[]; // customers: the policies they hold
}

export const DOCUMENT_TYPES = [
  "police_report",
  "repair_estimate",
  "photos",
  "accident_report",
  "invoice",
  "other",
] as const;
export type DocumentType = (typeof DOCUMENT_TYPES)[number];
