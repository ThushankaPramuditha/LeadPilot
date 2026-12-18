import type { Research } from "@/lib/api/client";
import { formatDate } from "@/lib/format";

const host = (url: string) => {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
};

function Source({ url }: { url: string }) {
  return (
    <a className="source" href={url} target="_blank" rel="noreferrer">
      {host(url)}
    </a>
  );
}

function List({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <div>
      <h3>{title}</h3>
      <ul>
        {items.map((item, i) => (
          <li key={i}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

/** The research agent's brief: every hook and event links to the page it came from. */
export function ResearchBrief({ research }: { research: Research }) {
  const b = research.brief;
  return (
    <section className="card research">
      <header className="research-header">
        <h2>Research</h2>
        <span className="muted">
          ICP fit {b.icp_fit_score}/100 · {formatDate(research.created_at)}
        </span>
      </header>

      {b.do_not_contact_flags.length > 0 && (
        <div className="issue-blocker">
          <b className="text-inherit">Do not contact:</b>{" "}
          {b.do_not_contact_flags.map((f) => `${f.reason.replaceAll("_", " ")} (${f.evidence})`).join("; ")}
        </div>
      )}

      <p>{b.company_summary}</p>
      {b.what_they_sell && (
        <p>
          <b>Sells:</b> {b.what_they_sell}
        </p>
      )}
      <p className="muted">{b.icp_fit_reason}</p>

      {b.personalization_hooks.length > 0 && (
        <div>
          <h3>Personalization hooks</h3>
          <ul>
            {b.personalization_hooks.map((h, i) => (
              <li key={i}>
                {h.hook} <span className="muted">({h.confidence})</span> <Source url={h.source_url} />
              </li>
            ))}
          </ul>
        </div>
      )}

      {b.recent_events.length > 0 && (
        <div>
          <h3>Recent events</h3>
          <ul>
            {b.recent_events.map((e, i) => (
              <li key={i}>
                {e.date && <span className="muted">{e.date} · </span>}
                {e.fact} <Source url={e.source_url} />
              </li>
            ))}
          </ul>
        </div>
      )}

      {b.person_context.role_focus && (
        <p>
          <b>Role focus:</b> {b.person_context.role_focus}
        </p>
      )}
      <List title="Public activity" items={b.person_context.public_activity} />
      <List title="Likely pain points" items={b.likely_pain_points} />
      <List title="Hiring signals" items={b.hiring_signals} />
      <List title="Tech signals" items={b.tech_signals} />

      {research.sources.length > 0 && (
        <details>
          <summary className="muted">{research.sources.length} sources</summary>
          <ul>
            {research.sources.map((s) => (
              <li key={s.url}>
                <a href={s.url} target="_blank" rel="noreferrer">
                  {s.title || s.url}
                </a>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
