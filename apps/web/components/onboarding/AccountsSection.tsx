"use client";

import { Mail, ShieldCheck, UserRound } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api, ApiError, type ClientPlan, type InboxConnect, type Sender } from "@/lib/api/client";

const COUNTRIES = [
  ["US", "United States"],
  ["GB", "United Kingdom"],
  ["CA", "Canada"],
  ["AU", "Australia"],
  ["DE", "Germany"],
  ["FR", "France"],
  ["NL", "Netherlands"],
  ["IN", "India"],
  ["LK", "Sri Lanka"],
  ["AE", "United Arab Emirates"],
  ["SG", "Singapore"],
] as const;

const POLL_MS = 4000;
const message = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

function StatusBadge({ s }: { s: Sender }) {
  if (s.status === "connected") return <Badge variant="success">Connected</Badge>;
  if (s.status === "needs_pin") return <Badge variant="secondary">Code needed</Badge>;
  if (s.status === "failed") return <Badge variant="destructive">Not connected</Badge>;
  return <Badge variant="secondary">Signing in…</Badge>;
}

function SenderRow({
  sender,
  admin,
  onChanged,
}: {
  sender: Sender;
  admin: boolean;
  onChanged: () => void;
}) {
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function sendPin() {
    setBusy(true);
    setError(null);
    try {
      await api.submitPin(sender.id, pin);
      setPin("");
      onChanged();
    } catch (e) {
      setError(message(e, "Could not send the code"));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    const what = sender.channel === "linkedin" ? "LinkedIn account" : "inbox";
    if (!window.confirm(`Disconnect this ${what}? LeadPilot stops sending from it.`)) return;
    setBusy(true);
    setError(null);
    try {
      await api.removeSender(sender.id);
      onChanged();
    } catch (e) {
      setError(message(e, "Could not disconnect it"));
      setBusy(false);
    }
  }

  const Icon = sender.channel === "linkedin" ? UserRound : Mail;
  return (
    <li className="flex flex-col gap-2 rounded-md border border-border px-3 py-2">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="flex items-center gap-2">
          <Icon className="size-4 stroke-[1.5] text-subtle" aria-hidden />
          <span className="font-heading text-sm font-medium text-rocket-ink">
            {sender.display_name ? `${sender.display_name} · ` : ""}
            {sender.address}
          </span>
        </span>
        <span className="flex items-center gap-2">
          <StatusBadge s={sender} />
          {admin && (
            <Button variant="outline" size="sm" onClick={remove} disabled={busy}>
              Disconnect
            </Button>
          )}
        </span>
      </div>
      {sender.status === "connected" && !sender.in_campaign && (
        <p className="small muted m-0">Joins your campaign once LeadPilot has set it up.</p>
      )}
      {sender.status === "failed" && (
        <p className="small error m-0">
          {sender.failure_reason ?? "LinkedIn did not accept the sign-in."} Disconnect it and try
          again.
        </p>
      )}
      {sender.status === "needs_pin" && admin && (
        <div className="flex flex-wrap items-end gap-2">
          <label className="flex flex-col gap-1">
            <span className="small">Enter the code LinkedIn sent you (email, SMS or app)</span>
            <input
              inputMode="numeric"
              autoComplete="one-time-code"
              value={pin}
              onChange={(e) => setPin(e.target.value)}
              placeholder="123456"
            />
          </label>
          <Button onClick={sendPin} disabled={busy || pin.trim().length < 4}>
            {busy ? "Sending…" : "Send code"}
          </Button>
        </div>
      )}
      {error && <p className="small error m-0">{error}</p>}
    </li>
  );
}

function LinkedInForm({ onDone }: { onDone: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [country, setCountry] = useState("US");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function connect() {
    setBusy(true);
    setError(null);
    try {
      await api.connectLinkedIn(email.trim(), password, country);
      setEmail("");
      setPassword("");
      onDone();
    } catch (e) {
      setError(message(e, "Could not start the sign-in"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-3 rounded-md border border-border p-4">
      <div className="pair">
        <label>
          LinkedIn email
          <input
            type="email"
            autoComplete="off"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label>
          LinkedIn password
          <input
            type="password"
            autoComplete="off"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
      </div>
      <label>
        Where you usually use LinkedIn{" "}
        <span className="hint">LinkedIn sees the sign-in from this country</span>
        <select value={country} onChange={(e) => setCountry(e.target.value)}>
          {COUNTRIES.map(([code, name]) => (
            <option key={code} value={code}>
              {name}
            </option>
          ))}
        </select>
      </label>
      <div className="actions">
        <Button onClick={connect} disabled={busy || !email.includes("@") || !password}>
          {busy ? "Starting…" : "Connect LinkedIn"}
        </Button>
        {error && <span className="error">{error}</span>}
      </div>
    </div>
  );
}

const INBOX_HELP: Record<string, string> = {
  gmail:
    "Use an app password, not your normal password: Google Account → Security → 2-Step Verification → App passwords.",
  outlook:
    "Use an app password if your account has two-step verification: Microsoft account → Security → Advanced security options.",
  other: "Your email provider lists these servers in its mail-app setup guide.",
};

function InboxForm({ onDone }: { onDone: () => void }) {
  const [form, setForm] = useState<InboxConnect>({
    email: "",
    first_name: "",
    last_name: "",
    kind: "gmail",
    password: "",
    imap_host: "",
    imap_port: 993,
    smtp_host: "",
    smtp_port: 587,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (key: keyof InboxConnect) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  async function connect() {
    setBusy(true);
    setError(null);
    const other = form.kind === "other";
    try {
      await api.connectInbox({
        ...form,
        email: form.email.trim(),
        imap_host: other ? form.imap_host : null,
        imap_port: other ? Number(form.imap_port) : null,
        smtp_host: other ? form.smtp_host : null,
        smtp_port: other ? Number(form.smtp_port) : null,
      });
      onDone();
    } catch (e) {
      setError(message(e, "Could not connect this inbox"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-3 rounded-md border border-border p-4">
      <label>
        Email provider
        <select value={form.kind} onChange={set("kind")}>
          <option value="gmail">Google Workspace / Gmail</option>
          <option value="outlook">Microsoft 365 / Outlook</option>
          <option value="other">Other (IMAP/SMTP)</option>
        </select>
      </label>
      <div className="pair">
        <label>
          Sender first name
          <input value={form.first_name} onChange={set("first_name")} />
        </label>
        <label>
          Sender last name
          <input value={form.last_name ?? ""} onChange={set("last_name")} />
        </label>
      </div>
      <div className="pair">
        <label>
          Inbox address
          <input type="email" autoComplete="off" value={form.email} onChange={set("email")} />
        </label>
        <label>
          {form.kind === "other" ? "Password" : "App password"}
          <input
            type="password"
            autoComplete="off"
            value={form.password}
            onChange={set("password")}
          />
        </label>
      </div>
      {form.kind === "other" && (
        <>
          <div className="pair">
            <label>
              IMAP server
              <input value={form.imap_host ?? ""} onChange={set("imap_host")} placeholder="imap.example.com" />
            </label>
            <label>
              IMAP port
              <input type="number" value={form.imap_port ?? ""} onChange={set("imap_port")} />
            </label>
          </div>
          <div className="pair">
            <label>
              SMTP server
              <input value={form.smtp_host ?? ""} onChange={set("smtp_host")} placeholder="smtp.example.com" />
            </label>
            <label>
              SMTP port
              <input type="number" value={form.smtp_port ?? ""} onChange={set("smtp_port")} />
            </label>
          </div>
        </>
      )}
      <p className="small muted m-0">{INBOX_HELP[form.kind]}</p>
      <div className="actions">
        <Button
          onClick={connect}
          disabled={busy || !form.email.includes("@") || !form.password || !form.first_name.trim()}
        >
          {busy ? "Connecting…" : "Connect inbox"}
        </Button>
        {error && <span className="error">{error}</span>}
      </div>
    </div>
  );
}

/** Onboarding step 3: the client signs in to the LinkedIn accounts and inboxes LeadPilot
 * sends from. Logins go to the sending tool; LeadPilot never stores a password. */
export function AccountsSection({ onChanged }: { onChanged: () => void }) {
  const [senders, setSenders] = useState<Sender[] | null>(null);
  const [plan, setPlan] = useState<ClientPlan["plan"]>(null);
  const [admin, setAdmin] = useState(false);
  const [adding, setAdding] = useState<"linkedin" | "email" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  const load = useCallback(async () => {
    try {
      const list = await api.senders();
      setSenders(list);
      return list;
    } catch (e) {
      setError(message(e, "Could not load your accounts"));
      return null;
    }
  }, []);

  useEffect(() => {
    void load();
    api
      .myPlan()
      .then((p) => setPlan(p.plan))
      .catch(() => setPlan(null));
    api
      .me()
      .then((me) => setAdmin(me.role === "client_admin" || me.role === "platform_admin"))
      .catch(() => setAdmin(false));
  }, [load]);

  // While a LinkedIn sign-in is running, ask how it is going every few seconds.
  const pendingIds = (senders ?? [])
    .filter((s) => s.status === "connecting")
    .map((s) => s.id)
    .join(",");
  useEffect(() => {
    if (!pendingIds) return;
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      for (const id of pendingIds.split(",")) {
        try {
          await api.refreshSender(id);
        } catch {
          /* tried again on the next tick */
        }
      }
      if (cancelled) return;
      const list = await load();
      if (list && !list.some((s) => s.status === "connecting")) onChanged();
      setTick((t) => t + 1);
    }, POLL_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [pendingIds, tick, load, onChanged]);

  const changed = () => {
    setAdding(null);
    void load();
    onChanged();
  };

  const count = (channel: string) =>
    (senders ?? []).filter((s) => s.channel === channel && s.status !== "failed").length;
  const channels = plan?.channels ?? [];
  const linkedinLeft = plan ? plan.linkedin_accounts - count("linkedin") : 0;
  const inboxesLeft = plan ? plan.inboxes - count("email") : 0;

  return (
    <section className="card section flex flex-col gap-4" aria-labelledby="accounts-title">
      <div className="flex flex-col gap-1">
        <h2 id="accounts-title">3. Connect your accounts</h2>
        <p className="small muted m-0">
          The LinkedIn account and inboxes LeadPilot sends your messages from.
        </p>
        <p className="small m-0 flex items-start gap-2">
          <ShieldCheck className="mt-0.5 size-4 shrink-0 stroke-[1.5] text-rocket-blue" aria-hidden />
          Your passwords go straight to our sending partners to sign in. LeadPilot never stores
          them.
        </p>
      </div>
      {error && <p className="error">{error}</p>}
      {!plan && <p className="small muted m-0">Choose a plan first (step 1).</p>}
      {senders && senders.length > 0 && (
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {senders.map((s) => (
            <SenderRow key={s.id} sender={s} admin={admin} onChanged={changed} />
          ))}
        </ul>
      )}
      {plan && (
        <p className="small muted m-0">
          {channels.includes("linkedin") &&
            `LinkedIn accounts: ${count("linkedin")} of ${plan.linkedin_accounts}. `}
          {channels.includes("email") && `Inboxes: ${count("email")} of ${plan.inboxes}.`}
        </p>
      )}
      {admin && plan && adding === "linkedin" && <LinkedInForm onDone={changed} />}
      {admin && plan && adding === "email" && <InboxForm onDone={changed} />}
      {admin && plan && (
        <div className="flex flex-wrap gap-2">
          {channels.includes("linkedin") && linkedinLeft > 0 && adding !== "linkedin" && (
            <Button variant="outline" onClick={() => setAdding("linkedin")}>
              <UserRound className="size-4 stroke-[1.5]" aria-hidden /> Connect LinkedIn
            </Button>
          )}
          {channels.includes("email") && inboxesLeft > 0 && adding !== "email" && (
            <Button variant="outline" onClick={() => setAdding("email")}>
              <Mail className="size-4 stroke-[1.5]" aria-hidden /> Connect an inbox
            </Button>
          )}
          {adding && (
            <Button variant="ghost" onClick={() => setAdding(null)}>
              Cancel
            </Button>
          )}
        </div>
      )}
      {!admin && <p className="small muted m-0">Only admins of your workspace can connect accounts.</p>}
    </section>
  );
}
