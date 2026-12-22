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

// Mirrors the API's length limits (app/agents/writing/schemas.py): LinkedIn in
// characters, email in words. Over a limit QA shortens the text once; it never blocks.
export const CHAR_LIMITS: Record<string, number> = {
  li_invite: 200,
  li_msg_1: 400,
  li_followup_1: 250,
  li_followup_2: 200,
};
export const WORD_LIMITS: Record<string, [number, number]> = {
  email_1_subject: [2, 5],
  email_1_body: [50, 90],
  email_2_body: [25, 50],
  email_3_body: [15, 35],
};

export const wordCount = (text: string) => (text.trim() ? text.trim().split(/\s+/).length : 0);

/** "123/400" or "64 words · 50–90", and whether it is over the limit. */
export function lengthOf(name: string, text: string): { label: string; over: boolean } {
  if (name in CHAR_LIMITS) {
    const limit = CHAR_LIMITS[name];
    return { label: `${text.length}/${limit}`, over: text.length > limit };
  }
  const [low, high] = WORD_LIMITS[name] ?? [0, Infinity];
  const n = wordCount(text);
  return { label: `${n} words · ${low}–${high}`, over: n > high };
}

export const orderedVariables = (variables: Record<string, string>) =>
  Object.keys(VARIABLE_LABELS).filter((name) => name in variables);

type Issue = { severity?: string; type: string; fixed?: boolean };

/** Critical issues QA could not fix: these keep a lead in review. */
export const openCriticals = (issues: Issue[]) =>
  issues.filter((i) => i.severity !== "minor" && !i.fixed).length;

/** Callout class and label prefix for a QA issue: only open critical issues fail QA. */
export function issueStyle(issue: Issue): { className: string; label: string } {
  const type = issue.type.replaceAll("_", " ");
  if (issue.fixed) return { className: "issue-suggestion", label: `fixed by QA (${type})` };
  return issue.severity === "minor"
    ? { className: "issue-suggestion", label: `note (${type})` }
    : { className: "issue-blocker", label: type };
}
