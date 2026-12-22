// A thin client for the claims API. Every call goes to /api, which nginx (in Docker) or
// Vite (in development) forwards to FastAPI. Like a typed HttpClient wrapper in .NET.
import type {
  AuditEvent,
  Claim,
  Clause,
  DocumentType,
  EstimateLine,
  Recommendation,
} from "./types";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* no JSON body */
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as T;
}

const post = <T>(path: string, body?: unknown) =>
  call<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export interface NewClaim {
  policy_number: string;
  incident_date: string;
  description: string;
  amount_claimed: string;
  documents: DocumentType[];
  estimate: { line_id: string; description: string; net: string; vat: string }[];
}

export interface DecisionBody {
  recommendation_version: number;
  user: string;
  role: "handler" | "team_lead";
  action: "approve" | "reject" | "change";
  reason_code?: string;
  reason?: string;
  removed_line_ids?: string[];
}

export const api = {
  listClaims: () => call<Claim[]>("/claims?limit=100"),
  getClaim: (id: string) => call<Claim>(`/claims/${id}`),
  getEstimate: (id: string) => call<EstimateLine[]>(`/claims/${id}/estimate`),
  getRecommendation: (id: string) => call<Recommendation>(`/claims/${id}/recommendation`),
  getAudit: (id: string) => call<AuditEvent[]>(`/claims/${id}/audit`),
  getClauses: (version: string) => call<Clause[]>(`/wordings/${version}/clauses`),
  createClaim: (body: NewClaim) => post<Claim>("/claims", body),
  submit: (id: string) => post<Claim>(`/claims/${id}/submit`),
  answer: (id: string, text: string, documents: DocumentType[]) =>
    post<Claim>(`/claims/${id}/answers`, { text, documents }),
  specialist: (id: string, user: string, finding: "clear" | "suspicious", notes: string) =>
    post<Claim>(`/claims/${id}/specialist`, { user, finding, notes }),
  decide: (id: string, body: DecisionBody) => post<Claim>(`/claims/${id}/decision`, body),
  eventsUrl: (id: string) => `/api/claims/${id}/events`,
};
