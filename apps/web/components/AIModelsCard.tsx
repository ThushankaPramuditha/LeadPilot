"use client";

import { Cpu } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { IconTile } from "@/components/IconTile";
import { Button } from "@/components/ui/button";
import {
  api,
  ApiError,
  type AIModels,
  type AIModelsUpdate,
} from "@/lib/api/client";

type Step = AIModels["steps"][number];
type Model = AIModels["models"][number];
type Choice = Record<Step["step"], string>; // "" = the .env default

const ADMIN_ROLES = new Set(["client_admin", "platform_admin"]);

const usd = (n: number, digits = 3) => `$${n.toFixed(digits)}`;
const perMillion = (m: Model) =>
  m.input_usd_per_million == null || m.output_usd_per_million == null
    ? "price unknown"
    : `$${Number(m.input_usd_per_million)} in / $${Number(m.output_usd_per_million)} out per 1M tokens`;

/** Typical cost of one lead's step on a model: tokens at its price plus search fees. */
function stepCost(
  step: Step,
  model: Model | undefined,
  searchUsd: number,
): number | null {
  if (
    !model ||
    model.input_usd_per_million == null ||
    model.output_usd_per_million == null
  )
    return null;
  const tokens =
    (step.input_tokens * Number(model.input_usd_per_million) +
      step.output_tokens * Number(model.output_usd_per_million)) /
    1_000_000;
  return tokens + step.web_searches * searchUsd;
}

/** Settings → AI models: a model per pipeline step, with a live cost estimate per lead. */
export function AIModelsCard() {
  const [data, setData] = useState<AIModels | null>(null);
  const [choice, setChoice] = useState<Choice | null>(null);
  const [admin, setAdmin] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  function load(next: AIModels) {
    setData(next);
    setChoice(
      Object.fromEntries(
        next.steps.map((s) => [s.step, s.chosen ?? ""]),
      ) as Choice,
    );
  }

  useEffect(() => {
    api
      .aiModels()
      .then(load)
      .catch(() => setError("Could not load the AI models"));
    api
      .me()
      .then((me) => setAdmin(ADMIN_ROLES.has(me.role)))
      .catch(() => setAdmin(false));
  }, []);

  const models = useMemo(
    () => new Map((data?.models ?? []).map((m) => [m.id, m])),
    [data],
  );
  const searchUsd = Number(data?.web_search_usd ?? 0);

  if (!data || !choice) return error ? <p className="error">{error}</p> : null;
  // On a plan the plan picks the models; only LeadPilot changes them.
  const editable = admin && !data.set_by_plan;

  const rows = data.steps.map((step) => {
    const effective = choice[step.step] || step.default;
    const cost = stepCost(
      step,
      effective ? models.get(effective) : undefined,
      searchUsd,
    );
    const recommended = stepCost(step, models.get(step.recommended), searchUsd);
    return { step, effective, cost, recommended };
  });
  const missing = rows.filter((r) => !r.effective);
  const known = rows.every((r) => r.cost !== null);
  const total = rows.reduce((sum, r) => sum + (r.cost ?? 0), 0);
  const recommendedTotal = rows.reduce(
    (sum, r) => sum + (r.recommended ?? 0),
    0,
  );
  const dirty = data.steps.some((s) => (s.chosen ?? "") !== choice[s.step]);

  async function save() {
    if (!choice) return;
    setBusy(true);
    setMessage(null);
    setError(null);
    try {
      const body = Object.fromEntries(
        Object.entries(choice).map(([k, v]) => [k, v || null]),
      ) as AIModelsUpdate;
      load(await api.setAiModels(body));
      setMessage("Saved. New research and messages use these models.");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Saving failed");
    } finally {
      setBusy(false);
    }
  }

  function useRecommended() {
    if (!data) return;
    setChoice(
      Object.fromEntries(
        data.steps.map((s) => [s.step, s.recommended]),
      ) as Choice,
    );
    setMessage(null);
  }

  return (
    <section
      className="card section flex flex-col gap-6"
      aria-labelledby="ai-models-title"
    >
      <header className="flex items-start gap-4">
        <IconTile icon={Cpu} />
        <div className="flex flex-col gap-1">
          <h2 id="ai-models-title">AI models</h2>
          <p className="small muted m-0">
            Choose the OpenAI model for each step of the pipeline. Cheaper
            models lower the cost of every lead; the estimates below use a
            typical researched lead.
          </p>
        </div>
      </header>

      <ul className="m-0 flex list-none flex-col divide-y divide-border p-0">
        {rows.map(({ step, effective, cost }) => {
          const id = `model-${step.step}`;
          const current = effective ? models.get(effective) : undefined;
          return (
            <li
              key={step.step}
              className="grid gap-3 py-4 md:grid-cols-[1fr_260px_110px] md:items-start"
            >
              <div className="flex flex-col gap-1">
                <label
                  htmlFor={id}
                  className="font-heading font-medium text-rocket-ink"
                >
                  {step.label}
                </label>
                <span className="text-xs leading-[18px] text-subtle">
                  {step.description}
                </span>
                <span className="text-xs text-subtle">
                  Typical lead: {step.input_tokens.toLocaleString()} tokens
                  read, {step.output_tokens.toLocaleString()} written
                  {step.web_searches > 0 &&
                    `, about ${step.web_searches} web searches at ${usd(searchUsd, 2)} each`}
                  .
                </span>
              </div>
              <div className="flex flex-col gap-1">
                <select
                  id={id}
                  value={choice[step.step]}
                  disabled={!editable || busy}
                  onChange={(e) => {
                    setChoice({ ...choice, [step.step]: e.target.value });
                    setMessage(null);
                  }}
                >
                  <option value="">
                    {step.default
                      ? `Default (${models.get(step.default)?.label ?? step.default})`
                      : "Not set"}
                  </option>
                  {data.models
                    .filter((m) => m.selectable)
                    .map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.label}
                        {m.id === step.recommended ? " (recommended)" : ""}
                      </option>
                    ))}
                </select>
                {current && (
                  <span className="text-xs leading-[18px] text-subtle">
                    {current.note} {perMillion(current)}.
                  </span>
                )}
              </div>
              <div className="flex flex-col md:items-end">
                <span className="font-heading text-lg font-medium text-rocket-ink tabular-nums">
                  {cost === null ? "—" : usd(cost)}
                </span>
                <span className="text-xs text-subtle">per lead</span>
              </div>
            </li>
          );
        })}
      </ul>

      {missing.length > 0 && (
        <p className="issue-blocker">
          No model is set for {missing.map((r) => r.step.label).join(", ")}.
          Choose one, or research and writing will wait.
        </p>
      )}

      <div className="flex flex-wrap items-end justify-between gap-4 rounded-md bg-surface-ice px-4 py-3">
        <div className="flex flex-col gap-1" aria-live="polite">
          <span className="label">Estimated AI cost</span>
          <span className="font-heading text-h2 font-medium text-rocket-ink tabular-nums">
            {known ? `${usd(total)} per lead` : "—"}
          </span>
          {known && (
            <span className="text-sm text-subtle tabular-nums">
              {usd(total * 100, 2)} per 100 leads · recommended setup:{" "}
              {usd(recommendedTotal)} per lead
            </span>
          )}
        </div>
        {editable && (
          <div className="flex gap-2">
            <Button variant="outline" onClick={useRecommended} disabled={busy}>
              Use recommended
            </Button>
            <Button onClick={save} disabled={busy || !dirty}>
              {busy ? "Saving…" : "Save models"}
            </Button>
          </div>
        )}
      </div>

      <div className="small muted flex flex-col gap-1">
        <span>
          <b className="text-inherit">How the cost works.</b> OpenAI charges per
          token (about ¾ of a word): tokens the model reads (instructions, the
          lead&apos;s research, and for research the web pages it finds) and
          tokens it writes, including its own reasoning. Writing tokens cost
          about 6× more than reading them.
        </span>
        <span>
          Each web search adds {usd(searchUsd, 2)} whatever the model. Leads at
          a company researched in the last 30 days, or scoring under 70, skip
          part of the research and cost less. Repeated instructions are billed
          at a 90% discount (prompt caching), so real costs are usually a little
          lower.
        </span>
        <span>
          Actual spend is shown on each lead&apos;s page and on the dashboard.
          {data.set_by_plan
            ? " These models come with your plan."
            : !admin && " Only admins can change the models."}
        </span>
      </div>

      {message && (
        <p className="small" role="status">
          {message}
        </p>
      )}
      {error && <p className="error">{error}</p>}
    </section>
  );
}
