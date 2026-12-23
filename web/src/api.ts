// A thin client for the claims API. Every call goes to /api, which nginx (in Docker) or
// Vite (in development) forwards to FastAPI. Like a typed HttpClient wrapper in .NET.
import { EventSource } from "eventsource";
import type {
  AgentRun,
  AuditEvent,
  Claim,
  Clause,
  CoverType,
  DocumentType,
  EstimateLine,
  Fact,
  FileInfo,
  Recommendation,
  User,
} from "./types";

// Where the access token comes from: auth.ts, set once by App.tsx. The API checks the token on
// every call (claims_api/auth.py).
let accessToken: () => Promise<string> = async () => "";
export const setTokenSource = (source: () => Promise<string>) => {
  accessToken = source;
};

// Every request goes through here, also file downloads and live updates. The token is always
// in a header and never in an address, because addresses end up in the logs of proxies.
async function fetchWithToken(path: string | URL, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${await accessToken()}`);
  return fetch(path, { ...init, headers });
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  // A FormData body (file upload) sets its own Content-Type with the multipart boundary.
  const headers: Record<string, string> =
    typeof init?.body === "string" ? { "Content-Type": "application/json" } : {};
  const response = await fetchWithToken(`/api${path}`, { ...init, headers });
  if (!response.ok) throw await refusal(response);
  return response;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await send(path, init);
  if (response.status === 204) return undefined as T; // "No Content": there is no body
  return (await response.json()) as T;
}

async function refusal(response: Response): Promise<ApiError> {
  let detail = response.statusText;
  try {
    const body = await response.json();
    detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
  } catch {
    /* no JSON body */
  }
  return new ApiError(response.status, detail);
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
  cover_type?: CoverType;
}

export const api = {
  me: () => call<User>("/me"),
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
  deleteDraft: (id: string) => call<void>(`/claims/${id}`, { method: "DELETE" }),
  uploadFile: (id: string, kind: DocumentType, file: File) => {
    const form = new FormData();
    form.append("kind", kind);
    form.append("file", file);
    return call<FileInfo>(`/claims/${id}/files`, { method: "POST", body: form });
  },
  // Sends the files one after the other. A refused file does not stop the ones after it.
  uploadFiles: async (id: string, files: [DocumentType, File][]) => {
    const done: string[] = [];
    const refused: string[] = [];
    for (const [kind, file] of files) {
      try {
        done.push((await api.uploadFile(id, kind, file)).file_name);
      } catch (e) {
        refused.push(`${file.name} (${(e as Error).message})`);
      }
    }
    return { done, refused };
  },
  listFiles: (id: string) => call<FileInfo[]>(`/claims/${id}/files`),
  getFacts: (id: string) => call<Fact[]>(`/claims/${id}/facts`),
  // Files and page pictures are fetched like everything else, with the token in a header.
  // An <img src> or <a href> could only send it in the address, where logs would keep it.
  getFile: async (id: string, fileId: number) =>
    (await send(`/claims/${id}/files/${fileId}`)).blob(),
  getPage: async (id: string, fileId: number, page: number) =>
    (await send(`/claims/${id}/files/${fileId}/pages/${page}`)).blob(),
  getAgentRuns: (id: string) => call<AgentRun[]>(`/claims/${id}/agent-runs`),
  // The browser's own EventSource cannot send headers; this one works the same and can. Each
  // time it connects again it asks for a fresh token.
  openEvents: (id: string) => new EventSource(`/api/claims/${id}/events`, { fetch: fetchWithToken }),
};
