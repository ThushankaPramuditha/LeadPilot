// Server-side calls to the FastAPI backend's sign-in endpoints (/internal/auth/*).
// Never import from client components: it uses INTERNAL_API_KEY.

export const API_URL = process.env.API_URL ?? "http://localhost:8000";

export interface BackendUser {
  id: string;
  email: string;
  client_id: string;
  role: string;
}

export type BackendResult = { ok: true; user: BackendUser } | { ok: false; detail: string };

export async function internalAuth(
  path: "password" | "google",
  body: Record<string, unknown>,
): Promise<BackendResult> {
  const key = process.env.INTERNAL_API_KEY;
  if (!key) throw new Error("INTERNAL_API_KEY is not set");
  const resp = await fetch(`${API_URL}/internal/auth/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Internal-Key": key },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (resp.ok) return { ok: true, user: (await resp.json()) as BackendUser };
  let detail = "Sign-in failed";
  try {
    const data = (await resp.json()) as { detail?: unknown };
    if (typeof data.detail === "string") detail = data.detail;
  } catch {
    /* non-JSON error */
  }
  return { ok: false, detail };
}
