// Typed client for the LeadPilot API. Types come from FastAPI's OpenAPI schema:
// regenerate with `npm run gen:api` after API schema changes (ARCHITECTURE.md §13).
import type { components } from "./schema";

type Schemas = components["schemas"];
export type Lead = Schemas["LeadOut"];
export type LeadDetail = Schemas["LeadDetail"];
export type Research = Schemas["ResearchOut"];
export type LeadPage = Schemas["LeadPage"];
export type LeadStatus = Schemas["LeadStatus"];
export type LeadSource = Schemas["LeadSourceKind"];
export type Channel = Schemas["Channel"];
export type UploadResult = Schemas["LeadUploadResult"];
export type SourcingRun = Schemas["SourcingRunOut"];
export type SalesNavOrder = Schemas["SalesNavOrderOut"];
export type Competitors = Schemas["CompetitorsOut"];
export type Progress = Schemas["ProgressOut"];
export type Stage = Schemas["LeadProgressOut"]["stage"];
export type ClientOverview = Schemas["ClientOverview"];
export type ClientProfileUpdate = Schemas["ClientProfileUpdate"];
export type ClientMode = Schemas["ClientMode"];
export type AIModels = Schemas["AIModelsOut"];
export type AIModelsUpdate = Schemas["AIModelsUpdate"];
export type IcpProfile = Schemas["IcpProfile"];
export type DraftResponse = Schemas["DraftResponse"];
export type IntegrationOut = Schemas["IntegrationOut"];
export type IntegrationSaved = Schemas["IntegrationSaved"];
export type IntegrationProvider = Schemas["IntegrationProvider"];
export type Campaign = Schemas["CampaignOut"];
export type CampaignMappingIn = Schemas["CampaignMappingIn"];
export type CampaignMappings = Schemas["CampaignMappingsOut"];

export type Me = Schemas["MeOut"];
export type MessageSet = Schemas["MessageSetOut"];
export type ReviewItem = Schemas["ReviewItem"];
export type ReviewPage = Schemas["ReviewPage"];
export type QAIssue = Schemas["QAIssue"];
export type ChannelStatus = Schemas["ChannelStatusOut"];
export type Reply = Schemas["ReplyOut"];
export type ReplyItem = Schemas["ReplyItem"];
export type ReplyPage = Schemas["ReplyPage"];
export type ClassifyIn = Schemas["ClassifyIn"];
export type ReplyLabel = ClassifyIn["label"];
export type InterestedPage = Schemas["InterestedPage"];
export type DashboardSummary = Schemas["DashboardSummary"];
export type RepliesByWeek = Schemas["RepliesByWeek"];
export type SourcesReport = Schemas["SourcesReport"];
export type PlatformKey = Schemas["PlatformKeyOut"];
export type PlatformKeySaved = Schemas["PlatformKeySaved"];
export type ClientHealth = Schemas["ClientHealthOut"];
export type ClientSending = Schemas["ClientSendingOut"];
export type ClientKeySaved = Schemas["ClientKeySaved"];
export type Plan = Schemas["PlanOut"];
export type PlanIn = Schemas["PlanIn"];
export type ClientPlan = Schemas["ClientPlanOut"];

export interface CsvExport {
  blob: Blob;
  filename: string;
  count: number;
}

// Same-origin proxy (app/api/backend): it adds the API token for the signed-in user.
const BASE = "/api/backend";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

function jsonBody(method: string, body: unknown): RequestInit {
  return {
    method,
    body: JSON.stringify(body),
    headers: { "Content-Type": "application/json" },
  };
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const resp = await fetch(`${BASE}${path}`, init);
  if (resp.status === 401 && typeof window !== "undefined") {
    window.location.href = `/login?callbackUrl=${encodeURIComponent(window.location.pathname)}`;
  }
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const body = await resp.json();
      detail =
        typeof body.detail === "string"
          ? body.detail
          : JSON.stringify(body.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(resp.status, detail);
  }
  if (resp.status === 204) return undefined as T;
  return resp.json() as Promise<T>;
}

/** A file download (CSV), with the lead count from a header. POST when there is a body. */
async function download(path: string, body?: unknown): Promise<CsvExport> {
  const resp = await fetch(
    `${BASE}${path}`,
    body === undefined ? {} : jsonBody("POST", body),
  );
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const err = await resp.json();
      detail =
        typeof err.detail === "string"
          ? err.detail
          : JSON.stringify(err.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(resp.status, detail);
  }
  const disposition = resp.headers.get("content-disposition") ?? "";
  const filename = /filename="([^"]+)"/.exec(disposition)?.[1] ?? "export.csv";
  return {
    blob: await resp.blob(),
    filename,
    count: Number(resp.headers.get("x-lead-count") ?? "0"),
  };
}

export interface LeadQuery {
  status?: LeadStatus[];
  min_score?: number;
  source?: LeadSource;
  channel?: Channel;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface ReplyQuery {
  needs_review?: boolean;
  classification?: ReplyLabel | "unclassified";
  lead_id?: string;
  limit?: number;
  offset?: number;
}

function toSearch(query: LeadQuery | ReplyQuery): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === "") continue;
    for (const v of Array.isArray(value) ? value : [value])
      params.append(key, String(v));
  }
  const s = params.toString();
  return s ? `?${s}` : "";
}

export const api = {
  listLeads: (query: LeadQuery = {}) =>
    request<LeadPage>(`/leads${toSearch(query)}`),
  leadProgress: (lead_ids: string[]) =>
    request<Progress>("/leads/progress", jsonBody("POST", { lead_ids })),
  getLead: (id: string) =>
    request<LeadDetail>(`/leads/${encodeURIComponent(id)}`),
  findLeads: (limit: number) =>
    request<SourcingRun>("/sourcing/run", jsonBody("POST", { limit })),
  competitors: () => request<Competitors>("/competitors"),
  removeCompetitor: (id: string) =>
    request<void>(`/competitors/${id}`, { method: "DELETE" }),
  refreshCompetitors: () =>
    request<Competitors>("/competitors/refresh", { method: "POST" }),
  salesNavLists: () => request<SalesNavOrder[]>("/sourcing/sales-nav"),
  startSalesNavList: (search_url: string, limit: number) =>
    request<SalesNavOrder>("/sourcing/sales-nav", jsonBody("POST", { search_url, limit })),
  uploadLeads: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<UploadResult>("/uploads/leads", { method: "POST", body });
  },

  // Account
  listReview: (offset = 0, limit = 20) =>
    request<ReviewPage>(`/review?offset=${offset}&limit=${limit}`),
  listSent: (offset = 0, limit = 20) =>
    request<ReviewPage>(`/review/sent?offset=${offset}&limit=${limit}`),
  approveMessages: (id: string) =>
    request<MessageSet>(`/review/${encodeURIComponent(id)}/approve`, {
      method: "POST",
    }),
  rejectMessages: (id: string, reason: string) =>
    request<Lead>(
      `/review/${encodeURIComponent(id)}/reject`,
      jsonBody("POST", { reason }),
    ),
  editMessages: (id: string, variables: Record<string, string>) =>
    request<MessageSet>(
      `/review/${encodeURIComponent(id)}`,
      jsonBody("PUT", { variables }),
    ),
  sendingStatus: () => request<ChannelStatus[]>("/sending"),
  exportApproved: (channel: Channel, mark_sent: boolean) =>
    download("/exports/approved", { channel, mark_sent }),
  listReplies: (query: ReplyQuery = {}) =>
    request<ReplyPage>(`/replies${toSearch(query)}`),
  classifyReply: (id: string, body: ClassifyIn) =>
    request<Reply>(
      `/replies/${encodeURIComponent(id)}/classification`,
      jsonBody("PUT", body),
    ),
  interested: (offset = 0, limit = 20) =>
    request<InterestedPage>(
      `/reports/interested?offset=${offset}&limit=${limit}`,
    ),
  exportInterested: () => download("/reports/interested.csv"),
  dashboard: () => request<DashboardSummary>("/dashboard/summary"),
  sources: () => request<SourcesReport>("/dashboard/sources"),
  repliesByWeek: (weeks = 12) =>
    request<RepliesByWeek>(`/dashboard/replies?weeks=${weeks}`),
  me: () => request<Me>("/me"),
  changePassword: (new_password: string, current_password?: string) =>
    request<void>(
      "/me/password",
      jsonBody("PUT", { new_password, current_password }),
    ),

  // Onboarding and settings
  getClient: () => request<ClientOverview>("/client"),
  updateProfile: (profile: ClientProfileUpdate) =>
    request<ClientOverview>("/client/profile", jsonBody("PUT", profile)),
  setMode: (mode: ClientMode) =>
    request<ClientOverview>("/client/mode", jsonBody("PUT", { mode })),
  aiModels: () => request<AIModels>("/client/ai-models"),
  setAiModels: (body: AIModelsUpdate) =>
    request<AIModels>("/client/ai-models", jsonBody("PUT", body)),
  draftProfile: (website_url: string) =>
    request<DraftResponse>(
      "/onboarding/draft",
      jsonBody("POST", { website_url }),
    ),
  listIntegrations: () => request<IntegrationOut[]>("/integrations"),
  saveIntegration: (provider: IntegrationProvider, api_key: string) =>
    request<IntegrationSaved>(
      `/integrations/${provider}`,
      jsonBody("PUT", { api_key }),
    ),
  listCampaigns: (provider: IntegrationProvider) =>
    request<Campaign[]>(`/integrations/${provider}/campaigns`),
  startClient: () => request<ClientOverview>("/client/start", { method: "POST" }),
  pauseClient: () => request<ClientOverview>("/client/pause", { method: "POST" }),

  myPlan: () => request<ClientPlan>("/client/plan"),
  offeredPlans: () => request<Plan[]>("/client/plans"),
  choosePlan: (plan_id: string) =>
    request<ClientPlan>("/client/plan", jsonBody("PUT", { plan_id })),
  getMappings: () => request<CampaignMappings>("/campaign-mappings"),
  saveMappings: (mappings: CampaignMappingIn[]) =>
    request<CampaignMappings>(
      "/campaign-mappings",
      jsonBody("PUT", { mappings }),
    ),

  // Platform admins only (superadmin): the platform's keys and each client's sending.
  admin: {
    platformKeys: () => request<PlatformKey[]>("/admin/platform-keys"),
    savePlatformKey: (provider: IntegrationProvider, api_key: string) =>
      request<PlatformKeySaved>(
        `/admin/platform-keys/${provider}`,
        jsonBody("PUT", { api_key }),
      ),
    rotateWebhookSecret: (provider: IntegrationProvider) =>
      request<{ webhook_secret: string }>(
        `/admin/platform-keys/${provider}/webhook-secret`,
        { method: "POST" },
      ),
    clients: () => request<ClientHealth[]>("/admin/clients"),
    clientSending: (clientId: string) =>
      request<ClientSending>(`/admin/clients/${encodeURIComponent(clientId)}/sending`),
    saveClientKey: (clientId: string, provider: IntegrationProvider, api_key: string) =>
      request<ClientKeySaved>(
        `/admin/clients/${encodeURIComponent(clientId)}/keys/${provider}`,
        jsonBody("PUT", { api_key }),
      ),
    removeClientKey: (clientId: string, provider: IntegrationProvider) =>
      request<{ campaign_cleared: boolean }>(
        `/admin/clients/${encodeURIComponent(clientId)}/keys/${provider}`,
        { method: "DELETE" },
      ),
    clientCampaigns: (clientId: string, provider: IntegrationProvider) =>
      request<Campaign[]>(
        `/admin/clients/${encodeURIComponent(clientId)}/campaigns/${provider}`,
      ),
    saveClientMappings: (clientId: string, mappings: CampaignMappingIn[]) =>
      request<CampaignMappings>(
        `/admin/clients/${encodeURIComponent(clientId)}/campaign-mappings`,
        jsonBody("PUT", { mappings }),
      ),
    plans: () => request<Plan[]>("/admin/plans"),
    createPlan: (body: PlanIn) => request<Plan>("/admin/plans", jsonBody("POST", body)),
    updatePlan: (planId: string, body: PlanIn) =>
      request<Plan>(`/admin/plans/${encodeURIComponent(planId)}`, jsonBody("PUT", body)),
    assignPlan: (clientId: string, plan_id: string | null) =>
      request<ClientPlan>(
        `/admin/clients/${encodeURIComponent(clientId)}/plan`,
        jsonBody("PUT", { plan_id }),
      ),
  },
};
