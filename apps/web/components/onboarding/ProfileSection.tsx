"use client";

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

/** Fill the form from an AI draft; fields the draft doesn't cover are kept. */
function applyDraft(f: Form, { draft }: DraftResponse): Form {
  return {
    ...f,
    offer: draft.offer,
    description: draft.ideal_customer,
    painPoints: lines(draft.pain_points),
    titles: lines(draft.suggested_titles),
    industries: lines(draft.suggested_industries),
    brandVoice: draft.brand_voice,
  };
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
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const set = (key: keyof Form) => (e: { target: { value: string } }) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  async function runDraft() {
    setDrafting(true);
    setError(null);
    setMessage(null);
    try {
      const url = /^https?:\/\//i.test(website.trim()) ? website.trim() : `https://${website.trim()}`;
      const result = await api.draftProfile(url);
      setDraft(result);
      setForm((f) => applyDraft(f, result));
      setMessage("Draft filled in below. Review and edit it, then save.");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Drafting failed");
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
          Company name
          <input value={form.name} onChange={set("name")} />
        </label>
        <label className="wide">
          Offer: what you sell and the outcome
          <textarea rows={3} value={form.offer} onChange={set("offer")} />
        </label>
        <label className="wide">
          Ideal customer
          <textarea rows={3} value={form.description} onChange={set("description")} />
        </label>
        <label>
          Pain points you solve <span className="hint">one per line</span>
          <textarea rows={4} value={form.painPoints} onChange={set("painPoints")} />
        </label>
        <label>
          Target job titles <span className="hint">one per line, used in scoring</span>
          <textarea rows={4} value={form.titles} onChange={set("titles")} />
        </label>
        <label>
          Target industries <span className="hint">one per line</span>
          <textarea rows={4} value={form.industries} onChange={set("industries")} />
        </label>
        <label>
          Seniorities <span className="hint">c_suite, vp, head, director, manager…</span>
          <textarea rows={4} value={form.seniorities} onChange={set("seniorities")} />
        </label>
        <label>
          Locations <span className="hint">one per line</span>
          <textarea rows={3} value={form.locations} onChange={set("locations")} />
        </label>
        <div className="pair">
          <label>
            Company size min
            <input type="number" min={1} value={form.sizeMin} onChange={set("sizeMin")} />
          </label>
          <label>
            Company size max
            <input type="number" min={1} value={form.sizeMax} onChange={set("sizeMax")} />
          </label>
        </div>
        <label className="wide">
          Brand voice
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
            Monthly budget (USD)
            <input type="number" min={0} step="0.01" value={form.budget} onChange={set("budget")} />
          </label>
        </div>
        <label>
          New leads per day <span className="hint">from Apollo, about 1 credit each; 0 = off</span>
          <input
            type="number"
            min={0}
            max={5000}
            value={form.dailyQuota}
            onChange={set("dailyQuota")}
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
