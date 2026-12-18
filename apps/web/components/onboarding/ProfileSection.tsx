"use client";

import { Sparkles } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  api,
  ApiError,
  type ClientOverview,
  type ClientProfileUpdate,
  type DraftResponse,
} from "@/lib/api/client";

type Profile = ClientOverview["profile"];

interface Form {
  name: string;
  offer: string;
  description: string;
  painPoints: string;
  titles: string;
  seniorities: string;
  industries: string;
  locations: string;
  sizeMin: string;
  sizeMax: string;
  brandVoice: string;
  bannedPhrases: string;
  scoreThreshold: string;
  budget: string;
  dailyQuota: string;
}

const lines = (items: string[] | undefined) => (items ?? []).join("\n");
const toList = (text: string) =>
  text
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean);
const toInt = (text: string) => (text.trim() ? Number.parseInt(text, 10) : null);

function fromProfile(p: Profile): Form {
  return {
    name: p.name,
    offer: p.offer ?? "",
    description: p.icp.description ?? "",
    painPoints: lines(p.icp.pain_points),
    titles: lines(p.icp.titles),
    seniorities: lines(p.icp.seniorities),
    industries: lines(p.icp.industries),
    locations: lines(p.icp.locations),
    sizeMin: p.icp.company_size_min?.toString() ?? "",
    sizeMax: p.icp.company_size_max?.toString() ?? "",
    brandVoice: p.brand_voice ?? "",
    bannedPhrases: lines(p.banned_phrases),
    scoreThreshold: String(p.score_threshold),
    budget: p.monthly_budget_usd?.toString() ?? "",
    dailyQuota: String(p.daily_lead_quota),
  };
}

function toUpdate(f: Form): ClientProfileUpdate {
  return {
    name: f.name,
    offer: f.offer,
    icp: {
      description: f.description,
      pain_points: toList(f.painPoints),
      titles: toList(f.titles),
      seniorities: toList(f.seniorities),
      industries: toList(f.industries),
      locations: toList(f.locations),
      company_size_min: toInt(f.sizeMin),
      company_size_max: toInt(f.sizeMax),
    },
    brand_voice: f.brandVoice,
    banned_phrases: toList(f.bannedPhrases),
    score_threshold: toInt(f.scoreThreshold) ?? 60,
    monthly_budget_usd: f.budget.trim() || null,
    daily_lead_quota: toInt(f.dailyQuota) ?? 0,
  };
}

const FIELD_LABELS: Partial<Record<keyof Form, string>> = {
  name: "Company name",
  offer: "Offer",
  description: "Ideal customer",
  painPoints: "Pain points",
  titles: "Job titles",
  industries: "Industries",
  seniorities: "Seniorities",
  locations: "Locations",
  sizeMin: "Company size min",
  sizeMax: "Company size max",
  brandVoice: "Brand voice",
};

/**
 * Fill the form from an AI draft. Only what the website gave is filled; every other
 * field keeps what the person already entered. Returns the form and the fields filled.
 */
function applyDraft(f: Form, { draft }: DraftResponse): { form: Form; filled: (keyof Form)[] } {
  const found: Partial<Form> = {};
  const text = (key: keyof Form, value: string | null | undefined) => {
    if (value?.trim()) found[key] = value.trim();
  };
  const list = (key: keyof Form, value: string[] | null | undefined) => {
    const items = (value ?? []).map((v) => v.trim()).filter(Boolean);
    if (items.length) found[key] = items.join("\n");
  };
  const size = (key: keyof Form, value: number | null | undefined) => {
    if (value != null && value > 0) found[key] = String(value);
  };
  text("name", draft.company_name);
  text("offer", draft.offer);
  text("description", draft.ideal_customer);
  list("painPoints", draft.pain_points);
  list("titles", draft.suggested_titles);
  list("industries", draft.suggested_industries);
  list("seniorities", draft.suggested_seniorities);
  list("locations", draft.target_locations);
  size("sizeMin", draft.customer_size_min);
  size("sizeMax", draft.customer_size_max);
  text("brandVoice", draft.brand_voice);
  return { form: { ...f, ...found }, filled: Object.keys(found) as (keyof Form)[] };
}

export function ProfileSection({
  profile,
  onSaved,
}: {
  profile: Profile;
  onSaved: (o: ClientOverview) => void;
}) {
  const [form, setForm] = useState<Form>(() => fromProfile(profile));
  const [website, setWebsite] = useState("");
  const [drafting, setDrafting] = useState(false);
  const [draft, setDraft] = useState<DraftResponse | null>(null);
  const [drafted, setDrafted] = useState<Set<keyof Form>>(new Set());
  const [draftNote, setDraftNote] = useState<string | null>(null);
  const [draftError, setDraftError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const set = (key: keyof Form) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));
  const onPlan = Boolean(profile.plan_id); // the plan sets the budget and daily leads

  // A small tag on fields the website draft filled, until the profile is saved.
  const tag = (key: keyof Form) =>
    drafted.has(key) ? (
      <span className="ml-1 inline-flex items-center gap-1 rounded-full bg-surface-ice px-2 text-xs font-medium text-[var(--status-verified-fg)]">
        <Sparkles className="size-3 stroke-[1.5]" aria-hidden />
        Drafted
      </span>
    ) : null;

  async function runDraft() {
    setDrafting(true);
    setError(null);
    setMessage(null);
    setDraftNote(null);
    setDraftError(null);
    try {
      const url = /^https?:\/\//i.test(website.trim()) ? website.trim() : `https://${website.trim()}`;
      const result = await api.draftProfile(url);
      const { form: next, filled } = applyDraft(form, result);
      setDraft(result);
      setForm(next);
      setDrafted(new Set(filled));
      setDraftNote(
        filled.length
          ? `Filled in ${filled.length} field(s) from the website: ${filled
              .map((k) => FIELD_LABELS[k])
              .join(", ")}. Check them below, then save.`
          : "The website didn't give enough to fill anything. Fill the profile in by hand.",
      );
    } catch (e) {
      setDraftError(
        e instanceof ApiError ? `Drafting failed: ${e.message}` : "Drafting failed. Try again.",
      );
    } finally {
      setDrafting(false);
    }
  }

  async function save() {
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const overview = await api.updateProfile(toUpdate(form));
      setForm(fromProfile(overview.profile));
      setDrafted(new Set());
      setDraftNote(null);
      onSaved(overview);
      setMessage("Profile saved.");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Saving failed");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="card section">
      <h2>1. Company profile</h2>
      <div className="draft-row">
        <input
          placeholder="Your website, e.g. acme.com"
          value={website}
          onChange={(e) => setWebsite(e.target.value)}
          disabled={drafting}
        />
        <Button onClick={runDraft} disabled={drafting || !website.trim()}>
          {drafting ? "Researching… (up to a minute)" : "Draft from website"}
        </Button>
      </div>
      {draftError && <p className="issue-blocker">{draftError}</p>}
      {draftNote && (
        <p role="status" className="m-0 rounded-md bg-surface-ice px-3 py-2 text-sm text-rocket-ink">
          {draftNote}
        </p>
      )}
      {draft && draft.sources.length > 0 && (
        <p className="muted small">
          Sources:{" "}
          {draft.sources.map((s, i) => (
            <span key={s.url}>
              {i > 0 && ", "}
              <a href={s.url} target="_blank" rel="noreferrer">
                {s.title || s.url}
              </a>
            </span>
          ))}
        </p>
      )}

      <div className="form-grid">
        <label>
          Company name {tag("name")}
          <input value={form.name} onChange={set("name")} />
        </label>
        <label className="wide">
          Offer: what you sell and the outcome {tag("offer")}
          <textarea rows={3} value={form.offer} onChange={set("offer")} />
        </label>
        <label className="wide">
          Ideal customer {tag("description")}
          <textarea rows={3} value={form.description} onChange={set("description")} />
        </label>
        <label>
          Pain points you solve <span className="hint">one per line</span> {tag("painPoints")}
          <textarea rows={4} value={form.painPoints} onChange={set("painPoints")} />
        </label>
        <label>
          Target job titles <span className="hint">one per line, used in scoring</span> {tag("titles")}
          <textarea rows={4} value={form.titles} onChange={set("titles")} />
        </label>
        <label>
          Target industries <span className="hint">one per line</span> {tag("industries")}
          <textarea rows={4} value={form.industries} onChange={set("industries")} />
        </label>
        <label>
          Seniorities <span className="hint">c_suite, vp, head, director, manager…</span> {tag("seniorities")}
          <textarea rows={4} value={form.seniorities} onChange={set("seniorities")} />
        </label>
        <label>
          Locations <span className="hint">one per line</span> {tag("locations")}
          <textarea rows={3} value={form.locations} onChange={set("locations")} />
        </label>
        <div className="pair">
          <label>
            Company size min {tag("sizeMin")}
            <input type="number" min={1} value={form.sizeMin} onChange={set("sizeMin")} />
          </label>
          <label>
            Company size max {tag("sizeMax")}
            <input type="number" min={1} value={form.sizeMax} onChange={set("sizeMax")} />
          </label>
        </div>
        <label className="wide">
          Brand voice {tag("brandVoice")}
          <textarea rows={2} value={form.brandVoice} onChange={set("brandVoice")} />
        </label>
        <label>
          Banned phrases <span className="hint">one per line, never used in messages</span>
          <textarea rows={3} value={form.bannedPhrases} onChange={set("bannedPhrases")} />
        </label>
        <div className="pair">
          <label>
            Minimum ICP score (0–100)
            <input
              type="number"
              min={0}
              max={100}
              value={form.scoreThreshold}
              onChange={set("scoreThreshold")}
            />
          </label>
          <label>
            Monthly budget (USD){onPlan && <span className="hint">set by your plan</span>}
            <input
              type="number"
              min={0}
              step="0.01"
              value={form.budget}
              onChange={set("budget")}
              disabled={onPlan}
            />
          </label>
        </div>
        <label>
          New leads per day{" "}
          <span className="hint">
            {onPlan ? "set by your plan" : "from Apollo, about 1 credit each; 0 = off"}
          </span>
          <input
            type="number"
            min={0}
            max={5000}
            value={form.dailyQuota}
            onChange={set("dailyQuota")}
            disabled={onPlan}
          />
        </label>
      </div>
      <div className="actions">
        <Button onClick={save} disabled={saving || !form.name.trim()}>
          {saving ? "Saving…" : "Save profile"}
        </Button>
        {message && <span className="ok">{message}</span>}
        {error && <span className="error">{error}</span>}
      </div>
    </section>
  );
}
