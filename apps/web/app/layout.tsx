import type { ReactNode } from "react";
import { Inter, Poppins, Roboto_Mono } from "next/font/google";

import { auth, signOut } from "@/auth";
import { Nav } from "@/components/Nav";
import { TopBar } from "@/components/TopBar";

import "./globals.css";

// DESIGN.md §3: Inter for headings, numbers and buttons; Poppins for body; Roboto Mono for labels.
const inter = Inter({ subsets: ["latin"], weight: ["500", "600"], variable: "--font-inter", display: "swap" });
const poppins = Poppins({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-poppins",
  display: "swap",
});
const robotoMono = Roboto_Mono({
  subsets: ["latin"],
  weight: ["500"],
  variable: "--font-roboto-mono",
  display: "swap",
});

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
    <html
      lang="en"
      className={`${inter.variable} ${poppins.variable} ${robotoMono.variable}`}
      suppressHydrationWarning
    >
      <body suppressHydrationWarning>
        {session?.user?.id ? (
          <div className="flex min-h-screen flex-col lg:flex-row">
            <Nav email={session.user.email ?? ""} logout={logout} />
            <div className="min-w-0 flex-1">
              <TopBar email={session.user.email ?? ""} />
              {children}
            </div>
          </div>
        ) : (
          children
        )}
      </body>
    </html>
  );
}
