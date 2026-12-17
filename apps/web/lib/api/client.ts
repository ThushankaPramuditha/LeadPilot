// Typed client for the LeadPilot API. Types come from FastAPI's OpenAPI schema:
// regenerate with `npm run gen:api` after API schema changes (ARCHITECTURE.md §13).
import type { components } from "./schema";

type Schemas = components["schemas"];
export type Lead = Schemas["LeadOut"];
export type LeadDetail = Schemas["LeadDetail"];
export type LeadPage = Schemas["LeadPage"];
export type LeadStatus = Schemas["LeadStatus"];
export type LeadSource = Schemas["LeadSourceKind"];
export type Channel = Schemas["Channel"];
export type UploadResult = Schemas["UploadResult"];

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

// Until the auth provider is wired up, use the dev token from scripts/dev_setup.py.
function authToken(): string | undefined {
  return process.env.NEXT_PUBLIC_DEV_TOKEN || undefined;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = authToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const resp = await fetch(`${API_URL}/api/v1${path}`, { ...init, headers });
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const body = await resp.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(resp.status, detail);
  }
  return resp.json() as Promise<T>;
}

export interface LeadQuery {
  status?: LeadStatus[];
  min_score?: number;
  source?: LeadSource;
  channel?: Channel;
  limit?: number;
  offset?: number;
}

function toSearch(query: LeadQuery): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === "") continue;
    for (const v of Array.isArray(value) ? value : [value]) params.append(key, String(v));
  }
  const s = params.toString();
  return s ? `?${s}` : "";
}

export const api = {
  listLeads: (query: LeadQuery = {}) => request<LeadPage>(`/leads${toSearch(query)}`),
  getLead: (id: string) => request<LeadDetail>(`/leads/${encodeURIComponent(id)}`),
  uploadLeads: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<UploadResult>("/uploads/leads", { method: "POST", body });
  },
};
