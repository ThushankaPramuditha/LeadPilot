// Campaign variables (ARCHITECTURE.md §10.1), in sequence order, with display labels.
export const VARIABLE_LABELS: Record<string, string> = {
  li_invite: "LinkedIn · connection note",
  li_msg_1: "LinkedIn · first message",
  li_followup_1: "LinkedIn · follow-up 1",
  li_followup_2: "LinkedIn · follow-up 2",
  email_1_subject: "Email · subject",
  email_1_body: "Email · first email",
  email_2_body: "Email · follow-up",
  email_3_body: "Email · close-out",
};

// Mirrors the API's QA limits (app/agents/qa/checks.py; li_invite from LI_INVITE_MAX_CHARS).
export const MAX_CHARS: Record<string, number> = {
  li_invite: 280,
  li_msg_1: 1000,
  li_followup_1: 700,
  li_followup_2: 500,
  email_1_subject: 80,
  email_1_body: 1200,
  email_2_body: 900,
  email_3_body: 600,
};

export const orderedVariables = (variables: Record<string, string>) =>
  Object.keys(VARIABLE_LABELS).filter((name) => name in variables);

/** Callout class and label prefix for a QA issue: blockers fail QA, suggestions do not. */
export function issueStyle(issue: { severity?: string; type: string }): {
  className: string;
  label: string;
} {
  const type = issue.type.replaceAll("_", " ");
  return issue.severity === "suggestion"
    ? { className: "issue-suggestion", label: `suggestion (${type})` }
    : { className: "issue-blocker", label: type };
}
