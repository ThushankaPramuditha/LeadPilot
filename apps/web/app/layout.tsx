import type { ReactNode } from "react";

import { auth, signOut } from "@/auth";
import { Nav } from "@/components/Nav";

import "./globals.css";

export const metadata = { title: "LeadPilot" };

export default async function RootLayout({ children }: { children: ReactNode }) {
  const session = await auth();

  async function logout() {
    "use server";
    await signOut({ redirectTo: "/login" });
  }

  return (
    // Browser extensions (Grammarly, etc.) add attributes to <html>/<body> before React
    // loads; this only silences attribute mismatches on these two tags, not their children.
    <html lang="en" suppressHydrationWarning>
      <body suppressHydrationWarning>
        {session?.user?.id ? (
          <div className="shell">
            <Nav email={session.user.email ?? ""} logout={logout} />
            {children}
          </div>
        ) : (
          children
        )}
      </body>
    </html>
  );
}
