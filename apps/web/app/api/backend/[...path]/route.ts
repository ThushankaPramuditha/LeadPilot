// Same-origin proxy to the FastAPI /api/v1 routes. The browser sends its Auth.js
// session cookie; this server adds a 2-minute signed API token for that user.
import { NextResponse, type NextRequest } from "next/server";

import { auth } from "@/auth";
import { apiToken } from "@/lib/server/apiToken";
import { API_URL } from "@/lib/server/backend";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const FORWARD_RESPONSE_HEADERS = ["content-type", "content-disposition", "x-lead-count"];

function sameOrigin(req: NextRequest): boolean {
  const origin = req.headers.get("origin");
  return origin === null || origin === req.nextUrl.origin;
}

async function proxy(req: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const session = await auth();
  if (!session?.user?.id) {
    return NextResponse.json({ detail: "Not signed in" }, { status: 401 });
  }
  if (!["GET", "HEAD"].includes(req.method) && !sameOrigin(req)) {
    return NextResponse.json({ detail: "Cross-site request refused" }, { status: 403 });
  }
  const { path } = await params;
  if (path.some((p) => p === "." || p === ".." || p === "")) {
    return NextResponse.json({ detail: "Bad path" }, { status: 400 });
  }

  const headers = new Headers({ Authorization: `Bearer ${await apiToken(session.user.id)}` });
  const contentType = req.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);

  const url = `${API_URL}/api/v1/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`;
  const hasBody = !["GET", "HEAD"].includes(req.method);
  let resp: Response;
  try {
    resp = await fetch(url, {
      method: req.method,
      headers,
      body: hasBody ? await req.arrayBuffer() : undefined,
      cache: "no-store",
    });
  } catch {
    return NextResponse.json({ detail: "The API is not reachable" }, { status: 502 });
  }

  const out = new Headers();
  for (const name of FORWARD_RESPONSE_HEADERS) {
    const value = resp.headers.get(name);
    if (value) out.set(name, value);
  }
  return new NextResponse(resp.status === 204 ? null : resp.body, {
    status: resp.status,
    headers: out,
  });
}

export { proxy as DELETE, proxy as GET, proxy as PATCH, proxy as POST, proxy as PUT };
