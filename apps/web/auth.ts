// Auth.js: sign-in with Google or email + password. Our backend decides who may
// sign in (only existing accounts) and checks passwords; Auth.js keeps the session
// in an encrypted cookie. The browser never holds an API token (see app/api/backend).
import NextAuth, { CredentialsSignin, type DefaultSession } from "next-auth";
import Credentials from "next-auth/providers/credentials";
import Google from "next-auth/providers/google";

import { internalAuth, type BackendUser } from "@/lib/server/backend";

declare module "next-auth" {
  interface User {
    role?: string;
    clientId?: string;
    rejected?: string; // Google login our backend refused (reason shown on /login)
  }
  interface Session {
    user: { id: string; role: string; clientId: string } & DefaultSession["user"];
  }
}

declare module "@auth/core/jwt" {
  interface JWT {
    uid?: string;
    role?: string;
    clientId?: string;
  }
}

class InvalidLogin extends CredentialsSignin {
  code = "invalid";
}

export const googleEnabled = Boolean(process.env.AUTH_GOOGLE_ID && process.env.AUTH_GOOGLE_SECRET);

const toUser = (u: BackendUser) => ({ id: u.id, email: u.email, role: u.role, clientId: u.client_id });

const providers = [
  Credentials({
    credentials: { email: {}, password: {} },
    async authorize(credentials) {
      const email = String(credentials?.email ?? "");
      const password = String(credentials?.password ?? "");
      if (!email || !password) throw new InvalidLogin();
      const result = await internalAuth("password", { email, password });
      if (!result.ok) throw new InvalidLogin();
      return toUser(result.user);
    },
  }),
  ...(googleEnabled
    ? [
        Google({
          // Map the Google profile to our own user. Runs on every Google sign-in.
          async profile(profile) {
            const result = await internalAuth("google", {
              google_sub: profile.sub,
              email: profile.email,
              email_verified: profile.email_verified === true,
            });
            if (!result.ok) return { id: `rejected:${profile.sub}`, rejected: result.detail };
            return toUser(result.user);
          },
        }),
      ]
    : []),
];

export const { handlers, auth, signIn, signOut } = NextAuth({
  providers,
  trustHost: true,
  session: { strategy: "jwt", maxAge: 8 * 60 * 60 },
  pages: { signIn: "/login", error: "/login" },
  callbacks: {
    signIn({ user }) {
      if (user.rejected) return `/login?error=${encodeURIComponent(user.rejected)}`;
      return true;
    },
    jwt({ token, user }) {
      if (user) {
        token.uid = user.id;
        token.role = user.role;
        token.clientId = user.clientId;
        token.email = user.email;
      }
      return token;
    },
    session({ session, token }) {
      session.user.id = token.uid ?? "";
      session.user.role = token.role ?? "";
      session.user.clientId = token.clientId ?? "";
      return session;
    },
    // Signed-in check for middleware.ts (pages only; /api routes check for themselves).
    authorized({ auth: session }) {
      return Boolean(session?.user?.id);
    },
  },
});
