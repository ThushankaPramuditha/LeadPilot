import { AuthError } from "next-auth";
import { redirect } from "next/navigation";

import { auth, googleEnabled, signIn } from "@/auth";
import { SectionLabel } from "@/components/SectionLabel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const MESSAGES: Record<string, string> = {
  CredentialsSignin: "Invalid email or password.",
  AccessDenied: "This account cannot sign in.",
  Configuration: "Sign-in is not configured correctly. Contact support.",
};

/** Only same-site paths, so a crafted link cannot send users elsewhere after sign-in. */
function safePath(value: string | undefined): string {
  return value && value.startsWith("/") && !value.startsWith("//") ? value : "/leads";
}

function errorText(error: string | undefined): string | null {
  if (!error) return null;
  return MESSAGES[error] ?? (error.length < 200 ? error : "Sign-in failed.");
}

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; callbackUrl?: string }>;
}) {
  const { error, callbackUrl } = await searchParams;
  const next = safePath(callbackUrl);
  if ((await auth())?.user?.id) redirect(next);

  async function passwordLogin(form: FormData) {
    "use server";
    try {
      await signIn("credentials", {
        email: form.get("email"),
        password: form.get("password"),
        redirectTo: next,
      });
    } catch (err) {
      if (err instanceof AuthError) redirect(`/login?error=${err.type}`);
      throw err; // the success redirect is thrown too
    }
  }

  async function googleLogin() {
    "use server";
    await signIn("google", { redirectTo: next });
  }

  const message = errorText(error);
  return (
    <main className="grid min-h-screen bg-white lg:grid-cols-2">
      <Brand />
      <div className="flex items-center justify-center px-6 py-12">
        <div className="flex w-full max-w-[400px] flex-col gap-6">
          <div className="flex flex-col gap-2">
            <SectionLabel>Sign in</SectionLabel>
            <h1>Welcome back</h1>
            <p className="m-0 text-subtle">Sign in to review leads, messages and replies.</p>
          </div>
          {message && (
            <p role="alert" className="issue-blocker">
              {message}
            </p>
          )}
          {googleEnabled && (
            <>
              <form action={googleLogin}>
                <Button type="submit" variant="secondary" className="w-full">
                  Continue with Google
                </Button>
              </form>
              <div className="flex items-center gap-3 text-xs text-subtle">
                <span className="h-px flex-1 bg-border" />
                or
                <span className="h-px flex-1 bg-border" />
              </div>
            </>
          )}
          <form action={passwordLogin} className="flex flex-col gap-4">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="email">Email</Label>
              <Input id="email" name="email" type="email" autoComplete="email" required />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="password">Password</Label>
              <Input
                id="password"
                name="password"
                type="password"
                autoComplete="current-password"
                required
              />
            </div>
            <Button type="submit" className="mt-2 w-full">
              Sign in
            </Button>
          </form>
          <p className="small muted">No account? Ask your LeadPilot admin to invite you.</p>
        </div>
      </div>
    </main>
  );
}

/** Left half: rocket blue, wordmark, tagline and a light space decoration (DESIGN.md §5.4, §8). */
function Brand() {
  const stars = [
    [12, 18, 1.5], [28, 9, 1], [44, 22, 2], [67, 12, 1], [82, 26, 1.5], [91, 8, 1],
    [8, 52, 1], [22, 71, 2], [36, 58, 1], [58, 80, 1.5], [74, 64, 1], [88, 88, 2],
    [15, 90, 1], [50, 40, 1], [95, 47, 1.5],
  ];
  return (
    <section className="relative hidden overflow-hidden bg-rocket-blue p-12 text-white lg:flex lg:flex-col lg:justify-between">
      <svg
        className="pointer-events-none absolute inset-0 size-full text-white"
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        aria-hidden
      >
        {stars.map(([x, y, r], i) => (
          <circle key={i} cx={x} cy={y} r={r / 6} fill="currentColor" opacity={0.6} />
        ))}
      </svg>
      <div
        className="pointer-events-none absolute -right-32 -bottom-32 size-[28rem] rounded-full bg-rocket-sky/25"
        aria-hidden
      />
      <div
        className="pointer-events-none absolute -right-8 -bottom-8 size-64 rounded-full border border-white/20"
        aria-hidden
      />
      <span className="relative font-heading text-2xl font-semibold tracking-tight">
        Lead<span className="text-rocket-yellow">Pilot</span>
      </span>
      <div className="relative flex max-w-md flex-col gap-4">
        <span className="label text-white/70">Outbound on autopilot</span>
        <p className="m-0 font-heading text-display font-semibold">
          Find the right leads. Write to them like a person. Hear back sooner.
        </p>
      </div>
      <span className="relative text-xs text-white/70">LinkedIn and email outreach, researched and checked.</span>
    </section>
  );
}
