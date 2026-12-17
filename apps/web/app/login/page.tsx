import { AuthError } from "next-auth";
import { redirect } from "next/navigation";

import { auth, googleEnabled, signIn } from "@/auth";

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
    <main className="login">
      <div className="card login-card">
        <h1>Sign in to LeadPilot</h1>
        {message && <p className="error">{message}</p>}
        {googleEnabled && (
          <>
            <form action={googleLogin}>
              <button className="button wide-button" type="submit">
                Continue with Google
              </button>
            </form>
            <div className="divider">or</div>
          </>
        )}
        <form action={passwordLogin} className="login-form">
          <label>
            Email
            <input name="email" type="email" autoComplete="email" required />
          </label>
          <label>
            Password
            <input name="password" type="password" autoComplete="current-password" required />
          </label>
          <button className="button wide-button" type="submit">
            Sign in
          </button>
        </form>
        <p className="muted small">No account? Ask your LeadPilot admin to invite you.</p>
      </div>
    </main>
  );
}
