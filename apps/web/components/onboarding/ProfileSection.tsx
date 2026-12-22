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
  hiringOn: string; // "1" when only companies hiring now are wanted
  hiringTitles: string;
  hiringDays: string;
  hiringLeadsOn: string; // "1" to find leads at companies hiring for some roles
  hiringLeadsTitles: string;
  hiringLeadsDays: string;
  fundingOn: string; // "1" when only recently funded companies are wanted
  fundingDays: string;
  fundingMin: string; // USD millions, "" = any amount
  techOn: string; // "1" when companies are chosen by their tools
  techUses: string;
  techNotUsing: string;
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
const toInt = (text: string) =>
  text.trim() ? Number.parseInt(text, 10) : null;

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
    hiringOn: p.icp.hiring ? "1" : "",
    hiringTitles: lines(p.icp.hiring?.job_titles),
    hiringDays: String(p.icp.hiring?.posted_within_days ?? 30),
    hiringLeadsOn: p.icp.hiring_leads ? "1" : "",
    hiringLeadsTitles: lines(p.icp.hiring_leads?.job_titles),
    hiringLeadsDays: String(p.icp.hiring_leads?.posted_within_days ?? 30),
    fundingOn: p.icp.funding ? "1" : "",
    techOn: p.icp.tech ? "1" : "",
    techUses: lines(p.icp.tech?.uses_any),
    techNotUsing: lines(p.icp.tech?.not_using),
    fundingDays: String(p.icp.funding?.within_days ?? 180),
    fundingMin: p.icp.funding?.min_amount_usd
      ? String(p.icp.funding.min_amount_usd / 1_000_000)
      : "",
    brandVoice: p.brand_voice ?? "",
    bannedPhrases: lines(p.banned_phrases),
    scoreThreshold: String(p.score_threshold),
    budget: p.monthly_budget_usd?.toString() ?? "",
    dailyQuota: String(p.daily_lead_quota),
  };
}

function toUpdate(f: Form, website: string): ClientProfileUpdate {
  return {
    name: f.name,
    offer: f.offer,
    website: website.trim(),
    icp: {
      description: f.description,
      pain_points: toList(f.painPoints),
      titles: toList(f.titles),
      seniorities: toList(f.seniorities),
      industries: toList(f.industries),
      locations: toList(f.locations),
      company_size_min: toInt(f.sizeMin),
      company_size_max: toInt(f.sizeMax),
      hiring:
        f.hiringOn && toList(f.hiringTitles).length
          ? {
              job_titles: toList(f.hiringTitles),
              posted_within_days: toInt(f.hiringDays) ?? 30,
              min_open_jobs: 1,
            }
          : null,
      hiring_leads:
        f.hiringLeadsOn && toList(f.hiringLeadsTitles).length
          ? {
              job_titles: toList(f.hiringLeadsTitles),
              posted_within_days: toInt(f.hiringLeadsDays) ?? 30,
            }
          : null,
      tech:
        f.techOn && (toList(f.techUses).length || toList(f.techNotUsing).length)
          ? { uses_any: toList(f.techUses), not_using: toList(f.techNotUsing) }
          : null,
      funding: f.fundingOn
        ? {
            within_days: toInt(f.fundingDays) ?? 180,
            min_amount_usd: f.fundingMin.trim()
              ? Math.round(Number.parseFloat(f.fundingMin) * 1_000_000)
              : null,
          }
        : null,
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
function applyDraft(
  f: Form,
  { draft }: DraftResponse,
): { form: Form; filled: (keyof Form)[] } {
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
  return {
    form: { ...f, ...found },
    filled: Object.keys(found) as (keyof Form)[],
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
  const [website, setWebsite] = useState(profile.website ?? "");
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
      const url = /^https?:\/\//i.test(website.trim())
        ? website.trim()
        : `https://${website.trim()}`;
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
        e instanceof ApiError
          ? `Drafting failed: ${e.message}`
          : "Drafting failed. Try again.",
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
      // The website is kept: competitors are found from it, among other things.
      const overview = await api.updateProfile(toUpdate(form, website));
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
        <p
          role="status"
          className="m-0 rounded-md bg-surface-ice px-3 py-2 text-sm text-rocket-ink"
        >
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
          <textarea
            rows={3}
            value={form.description}
            onChange={set("description")}
          />
        </label>
        <label>
          Pain points you solve <span className="hint">one per line</span>{" "}
          {tag("painPoints")}
          <textarea
            rows={4}
            value={form.painPoints}
            onChange={set("painPoints")}
          />
        </label>
        <label>
          Target job titles{" "}
          <span className="hint">one per line, used in scoring</span>{" "}
          {tag("titles")}
          <textarea rows={4} value={form.titles} onChange={set("titles")} />
        </label>
        <label>
          Target industries <span className="hint">one per line</span>{" "}
          {tag("industries")}
          <textarea
            rows={4}
            value={form.industries}
            onChange={set("industries")}
          />
        </label>
        <label>
          Seniorities{" "}
          <span className="hint">c_suite, vp, head, director, manager…</span>{" "}
          {tag("seniorities")}
          <textarea
            rows={4}
            value={form.seniorities}
            onChange={set("seniorities")}
          />
        </label>
        <label>
          Locations <span className="hint">one per line</span>{" "}
          {tag("locations")}
          <textarea
            rows={3}
            value={form.locations}
            onChange={set("locations")}
          />
        </label>
        <div className="pair">
          <label>
            Company size min {tag("sizeMin")}
            <input
              type="number"
              min={1}
              value={form.sizeMin}
              onChange={set("sizeMin")}
            />
          </label>
          <label>
            Company size max {tag("sizeMax")}
            <input
              type="number"
              min={1}
              value={form.sizeMax}
              onChange={set("sizeMax")}
            />
          </label>
        </div>
        <fieldset className="wide flex flex-col gap-2 rounded-md border border-border p-3">
          <label className="flex flex-row items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(form.hiringOn)}
              onChange={(e) =>
                setForm((f) => ({
                  ...f,
                  hiringOn: e.target.checked ? "1" : "",
                }))
              }
            />
            Only companies that are hiring right now
          </label>
          <p className="small muted m-0">
            A company hiring for a role you help with usually needs you now.
            Messages can then open with the open job, e.g. &ldquo;Saw
            you&apos;re hiring an SDR&hellip;&rdquo;.
          </p>
          {form.hiringOn && (
            <div className="pair">
              <label>
                Hiring for{" "}
                <span className="hint">
                  one role per line, e.g. SDR, Account Executive
                </span>
                <textarea
                  rows={3}
                  value={form.hiringTitles}
                  onChange={set("hiringTitles")}
                />
              </label>
              <label>
                Job posted in the last
                <select value={form.hiringDays} onChange={set("hiringDays")}>
                  <option value="7">7 days</option>
                  <option value="14">14 days</option>
                  <option value="30">30 days</option>
                  <option value="60">60 days</option>
                  <option value="90">90 days</option>
                </select>
              </label>
            </div>
          )}
          {form.hiringOn && !toList(form.hiringTitles).length && (
            <p className="small error m-0">
              Add at least one role, or untick this.
            </p>
          )}
        </fieldset>
        <fieldset className="wide flex flex-col gap-2 rounded-md border border-border p-3">
          <label className="flex flex-row items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(form.hiringLeadsOn)}
              onChange={(e) =>
                setForm((f) => ({
                  ...f,
                  hiringLeadsOn: e.target.checked ? "1" : "",
                }))
              }
            />
            Also find leads at companies hiring for these roles
          </label>
          <p className="small muted m-0">
            Every day, some leads come from companies with open jobs for these roles: the
            right people there, with the open job noted for the message. The other lead
            searches are not narrowed.
          </p>
          {form.hiringLeadsOn && (
            <div className="pair">
              <label>
                Roles{" "}
                <span className="hint">
                  one per line, e.g. SDR, Business Development Representative
                </span>
                <textarea
                  rows={3}
                  value={form.hiringLeadsTitles}
                  onChange={set("hiringLeadsTitles")}
                />
              </label>
              <label>
                Job posted in the last
                <select value={form.hiringLeadsDays} onChange={set("hiringLeadsDays")}>
                  <option value="7">7 days</option>
                  <option value="14">14 days</option>
                  <option value="30">30 days</option>
                  <option value="60">60 days</option>
                  <option value="90">90 days</option>
                </select>
              </label>
            </div>
          )}
          {form.hiringLeadsOn && !toList(form.hiringLeadsTitles).length && (
            <p className="small error m-0">
              Add at least one role, or untick this.
            </p>
          )}
        </fieldset>
        <fieldset className="wide flex flex-col gap-2 rounded-md border border-border p-3">
          <label className="flex flex-row items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(form.fundingOn)}
              onChange={(e) =>
                setForm((f) => ({
                  ...f,
                  fundingOn: e.target.checked ? "1" : "",
                }))
              }
            />
            Only companies that raised money recently
          </label>
          <p className="small muted m-0">
            A company that just raised has budget and pressure to grow. Messages
            can then open with it, e.g. &ldquo;Congrats on the Series
            A&hellip;&rdquo;.
          </p>
          {form.fundingOn && (
            <div className="pair">
              <label>
                Raised in the last
                <select value={form.fundingDays} onChange={set("fundingDays")}>
                  <option value="90">3 months</option>
                  <option value="180">6 months</option>
                  <option value="365">12 months</option>
                </select>
              </label>
              <label>
                At least{" "}
                <span className="hint">USD millions, empty = any amount</span>
                <input
                  type="number"
                  min={0}
                  step="0.5"
                  value={form.fundingMin}
                  onChange={set("fundingMin")}
                />
              </label>
            </div>
          )}
        </fieldset>
        <fieldset className="wide flex flex-col gap-2 rounded-md border border-border p-3">
          <label className="flex flex-row items-center gap-2">
            <input
              type="checkbox"
              checked={Boolean(form.techOn)}
              onChange={(e) =>
                setForm((f) => ({ ...f, techOn: e.target.checked ? "1" : "" }))
              }
            />
            Choose companies by the tools they use
          </label>
          <p className="small muted m-0">
            For example companies using HubSpot (you work with it), or not using
            a tool you replace.
          </p>
          {form.techOn && (
            <div className="pair">
              <label>
                Uses any of <span className="hint">one tool per line</span>
                <textarea
                  rows={3}
                  value={form.techUses}
                  onChange={set("techUses")}
                />
              </label>
              <label>
                Doesn&apos;t use <span className="hint">one tool per line</span>
                <textarea
                  rows={3}
                  value={form.techNotUsing}
                  onChange={set("techNotUsing")}
                />
              </label>
            </div>
          )}
          {form.techOn &&
            !toList(form.techUses).length &&
            !toList(form.techNotUsing).length && (
              <p className="small error m-0">
                Add at least one tool, or untick this.
              </p>
            )}
        </fieldset>
        <label className="wide">
          Brand voice {tag("brandVoice")}
          <textarea
            rows={2}
            value={form.brandVoice}
            onChange={set("brandVoice")}
          />
        </label>
        <label>
          Banned phrases{" "}
          <span className="hint">one per line, never used in messages</span>
          <textarea
            rows={3}
            value={form.bannedPhrases}
            onChange={set("bannedPhrases")}
          />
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
            {onPlan && <span className="hint">set by your plan</span>}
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
            {onPlan ? "set by your plan" : "found for you each day; 0 = off"}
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
