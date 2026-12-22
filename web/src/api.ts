// A thin client for the claims API. Every call goes to /api, which nginx (in Docker) or
// Vite (in development) forwards to FastAPI. Like a typed HttpClient wrapper in .NET.
import type {
  AgentRun,
  AuditEvent,
  Claim,
  Clause,
  DocumentType,
  EstimateLine,
  FileInfo,
  Recommendation,
} from "./types";

// The signed-in test user's token. The API checks it on every call (claims_api/auth.py);
// a real sign-in (Entra ID) would put a JWT here instead.
let token = "";
export const setToken = (name: string | null) => {
  token = name ? `dev-${name}` : "";
};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  // A FormData body (file upload) sets its own Content-Type with the multipart boundary.
  const headers: Record<string, string> = { Authorization: `Bearer ${token}` };
  if (typeof init?.body === "string") headers["Content-Type"] = "application/json";
  const response = await fetch(`/api${path}`, { ...init, headers });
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
  specialist: (id: string, finding: "clear" | "suspicious", notes: string) =>
    post<Claim>(`/claims/${id}/specialist`, { finding, notes }),
  decide: (id: string, body: DecisionBody) => post<Claim>(`/claims/${id}/decision`, body),
  retry: (id: string) => post<Claim>(`/claims/${id}/retry`),
  deleteDraft: async (id: string) => {
    const response = await fetch(`/api/claims/${id}`, {
      method: "DELETE",
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!response.ok) throw new ApiError(response.status, response.statusText);
  },
  uploadFile: (id: string, kind: DocumentType, file: File) => {
    const form = new FormData();
    form.append("kind", kind);
    form.append("file", file);
    return call<FileInfo>(`/claims/${id}/files`, { method: "POST", body: form });
  },
  listFiles: (id: string) => call<FileInfo[]>(`/claims/${id}/files`),
  getAgentRuns: (id: string) => call<AgentRun[]>(`/claims/${id}/agent-runs`),
  // EventSource and <a href> cannot send headers, so these carry the token in the URL.
  fileUrl: (id: string, fileId: number) => `/api/claims/${id}/files/${fileId}?token=${token}`,
  eventsUrl: (id: string) => `/api/claims/${id}/events?token=${token}`,
};
