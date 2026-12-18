// Pages need a signed-in user; unauthenticated visits go to /login.
// API routes are excluded: /api/auth is Auth.js itself and /api/backend returns 401.
export { auth as middleware } from "@/auth";

export const config = {
  matcher: ["/((?!api|login|_next/static|_next/image|favicon.ico).*)"],
};
