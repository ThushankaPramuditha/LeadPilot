"use client";

import { useCallback, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Mail, UserRound } from "lucide-react";

import { IconTile } from "@/components/IconTile";
import { Page, PageHeader } from "@/components/PageHeader";
import { Badge } from "@/components/ui/badge";
import {
  api,
  ApiError,
  type Channel,
  type ChannelStatus,
} from "@/lib/api/client";

// Clients never see the sending tools' names; the CSV hand-off is for platform admins.
const LABELS: Record<Channel, { name: string; tool: string; hint: string }> = {
  linkedin: {
    name: "LinkedIn",
    tool: "HeyReach",
    hint: "Import into a HeyReach campaign as a lead list; map the li_* columns to custom variables.",
  },
  email: {
    name: "Email",
    tool: "Instantly",
    hint: "Upload to an Instantly campaign; map the email_* columns to custom variables.",
  },
};

function save(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function ChannelCard({
  status,
  onChange,
  superadmin,
}: {
  status: ChannelStatus;
  onChange: () => void;
  superadmin: boolean;
}) {
  const label = LABELS[status.channel];
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function exportCsv(markSent: boolean) {
    if (
      markSent &&
      !window.confirm(
        `Mark ${status.waiting} lead(s) as sent by hand on ${label.name}? ` +
          `They will not be pushed to ${label.tool} later.`,
      )
    )
      return;
    setBusy(true);
    setError(null);
    try {
      const file = await api.exportApproved(status.channel, markSent);
      save(file.blob, file.filename);
      setNote(
        markSent
          ? `${file.count} lead(s) exported and marked as sent.`
          : `${file.count} lead(s) exported. Nothing was marked as sent.`,
      );
      onChange();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card section">
      <header className="flex flex-wrap items-center gap-3">
        <IconTile icon={status.channel === "email" ? Mail : UserRound} />
        <h2>{label.name}</h2>
        <Badge
          variant={status.ready ? "success" : "secondary"}
          className="ml-auto"
        >
          <span
            className={`size-1.5 rounded-full ${status.ready ? "bg-success" : "bg-subtle"}`}
            aria-hidden
          />
          {status.ready ? "Sending automatically" : "Being set up"}
        </Badge>
      </header>
      <p className="m-0">
        <strong className="font-heading text-h2 tabular-nums">
          {status.waiting}
        </strong>{" "}
        approved lead(s) waiting on {label.name}.
      </p>
      {status.ready ? (
        <p className="m-0 muted">
          Approved leads are sent every few minutes
          {status.channel === "email" ? ", email a little after LinkedIn" : ""}.
        </p>
      ) : (
        <p className="m-0 muted">
          {status.problem}. LeadPilot takes care of this; approved leads wait
          here and are sent as soon as it is ready.
        </p>
      )}
      {superadmin && !status.ready && (
        <p className="m-0 small muted">
          Platform admin: send by hand instead. Download the CSV, then mark the
          leads as sent once they are in {label.tool}. {label.hint}
        </p>
      )}
      {superadmin && (
        <div className="actions">
          <Button
            variant="secondary"
            disabled={busy || status.waiting === 0}
            onClick={() => exportCsv(false)}
          >
            Download CSV
          </Button>
          <Button
            disabled={busy || status.waiting === 0}
            onClick={() => exportCsv(true)}
          >
            Download &amp; mark as sent
          </Button>
        </div>
      )}
      {note && <p className="muted">{note}</p>}
      {error && <p className="error">{error}</p>}
    </section>
  );
}

export default function SendingPage() {
  const [channels, setChannels] = useState<ChannelStatus[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [superadmin, setSuperadmin] = useState(false);

  useEffect(() => {
    api
      .me()
      .then((me) => setSuperadmin(me.role === "platform_admin"))
      .catch(() => setSuperadmin(false));
  }, []);

  const load = useCallback(() => {
    api
      .sendingStatus()
      .then(setChannels)
      .catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, []);

  useEffect(load, [load]);

  return (
    <Page>
      <PageHeader
        section="Sending"
        title="Sending"
        description={
          <>
            LeadPilot sends your approved leads on LinkedIn and by email. Here
            you can see whether each channel is sending and how many leads are
            waiting.
          </>
        }
      />
      {error && <p className="error">{error}</p>}
      {channels === null && !error && <p className="muted">Loading…</p>}
      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        {channels?.map((c) => (
          <ChannelCard
            key={c.channel}
            status={c}
            onChange={load}
            superadmin={superadmin}
          />
        ))}
      </div>
    </Page>
  );
}
