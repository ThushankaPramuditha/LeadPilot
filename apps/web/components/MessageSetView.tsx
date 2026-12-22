import type { MessageSet } from "@/lib/api/client";
import { formatDate } from "@/lib/format";
import { issueStyle, openCriticals, orderedVariables, VARIABLE_LABELS } from "@/lib/messages";

export function QAStatus({ set }: { set: MessageSet }) {
  const issues = set.qa_result?.issues ?? [];
  const fixed = issues.filter((i) => i.fixed).length;
  const notes = issues.filter((i) => i.severity === "minor").length;
  if (set.qa_passed) {
    const extra = [fixed && `${fixed} fixed`, notes && `${notes} note(s)`].filter(Boolean);
    return (
      <span className="qa qa-pass">QA passed{extra.length ? ` · ${extra.join(" · ")}` : ""}</span>
    );
  }
  return <span className="qa qa-fail">QA: {openCriticals(issues)} critical issue(s)</span>;
}

/** Read-only view of one message-set version, issues shown under each message. */
export function MessageSetView({ set }: { set: MessageSet }) {
  const issues = set.qa_result?.issues ?? [];
  return (
    <section className="card messages">
      <header className="research-header">
        <h2>Messages · v{set.version}</h2>
        <span className="small muted flex flex-wrap items-center gap-1">
          <QAStatus set={set} />
          {set.approved_at ? ` · approved ${formatDate(set.approved_at)} by ${set.approved_by}` : ""}
        </span>
      </header>
      {issues
        .filter((i) => !i.variable)
        .map((i, n) => (
          <p key={n} className={issueStyle(i).className}>
            {issueStyle(i).label}: {i.detail}
          </p>
        ))}
      {orderedVariables(set.variables).map((name) => (
        <div key={name} className="message">
          <h3>{VARIABLE_LABELS[name]}</h3>
          <p className="message-text">{set.variables[name]}</p>
          {issues
            .filter((i) => i.variable === name)
            .map((i, n) => (
              <p key={n} className={issueStyle(i).className}>
                {issueStyle(i).label}: {i.detail}
              </p>
            ))}
        </div>
      ))}
    </section>
  );
}
