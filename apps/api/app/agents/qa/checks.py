"""Deterministic QA checks run before the LLM (§8.4): completeness, template leftovers,
lengths, names, banned phrases, distinct openers. Pure functions, no I/O.
"""

import re

from app.agents.qa.schemas import IssueType, QAIssue
from app.agents.writing.schemas import MessageVariables, WritingClient, WritingLead

# Limits besides li_invite (config: LI_INVITE_MAX_CHARS). Kept short on purpose:
# cold messages that run long are skimmed or ignored.
MAX_CHARS = {
    "li_msg_1": 1000,
    "li_followup_1": 700,
    "li_followup_2": 500,
    "email_1_subject": 80,
    "email_1_body": 1200,
    "email_2_body": 900,
    "email_3_body": 600,
}

_PLACEHOLDER = re.compile(
    r"\{\{|\}\}|\{[a-z_ ]+\}|\[(first ?name|last ?name|name|company|company name|title)\]"
    r"|<(first ?name|name|company)>|\bTODO\b|\bXXX\b|\blorem ipsum\b",
    re.IGNORECASE,
)
_GREETING = re.compile(r"^\s*(?:hi|hello|hey|dear)\s+([A-Z][\w'-]*)", re.IGNORECASE)
_COMPANY_SUFFIX = re.compile(
    r"[,.]?\s+(inc|llc|ltd|limited|corp|corporation|co|gmbh|plc|pty|sa|ag|bv)\.?$", re.IGNORECASE
)
_WORD = re.compile(r"[a-z0-9]+")

# Where the lead's first name and company are expected to appear.
NAME_EXPECTED = ("li_msg_1", "email_1_body")
COMPANY_EXPECTED_ANY = ("email_1_subject", "email_1_body")


def _norm(text: str) -> str:
    return " ".join(_WORD.findall(text.casefold()))


def company_key(name: str) -> str:
    return _norm(_COMPANY_SUFFIX.sub("", name.strip()))


def _opener(text: str) -> str:
    """First sentence after an optional greeting line, normalised."""
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    if lines and _GREETING.match(lines[0]) and len(lines[0]) < 40:
        lines = lines[1:]
    first = re.split(r"(?<=[.!?])\s", " ".join(lines), maxsplit=1)[0] if lines else ""
    return _norm(first)


def run_checks(
    variables: MessageVariables,
    expected: tuple[str, ...],
    lead: WritingLead,
    client: WritingClient,
    li_invite_max: int,
) -> list[QAIssue]:
    issues: list[QAIssue] = []

    def add(variable: str, type_: IssueType, detail: str) -> None:
        issues.append(QAIssue(variable=variable, type=type_, detail=detail))

    for name in expected:
        if not variables.get(name, "").strip():
            add(name, "other", "missing or empty")
    for name in variables:
        if name not in expected:
            add(name, "other", "not expected for this lead's channels")

    limits = MAX_CHARS | {"li_invite": li_invite_max}
    for name, text in variables.items():
        if (m := _PLACEHOLDER.search(text)) is not None:
            add(name, "placeholder", f"template leftover {m.group(0)!r}")
        if name in limits and len(text) > limits[name]:
            add(name, "too_long", f"{len(text)} characters; the limit is {limits[name]}")
        lowered = text.casefold()
        for phrase in client.banned_phrases:
            if phrase.strip() and phrase.casefold().strip() in lowered:
                add(name, "banned_claim", f"uses the banned phrase {phrase!r}")
        greeting = _GREETING.match(text)
        if (
            greeting
            and lead.first_name
            and greeting.group(1).casefold() != (lead.first_name.split()[0].casefold())
        ):
            add(name, "wrong_name", f"greets {greeting.group(1)!r}, not {lead.first_name!r}")

    if lead.first_name:
        first = lead.first_name.split()[0].casefold()
        for name in NAME_EXPECTED:
            body = variables.get(name)
            if body and first not in _WORD.findall(body.casefold()):
                add(name, "wrong_name", f"does not address {lead.first_name} by name")

    if lead.company_name and (key := company_key(lead.company_name)):
        texts = [variables[n] for n in COMPANY_EXPECTED_ANY if variables.get(n)]
        if texts and not any(key in _norm(t) for t in texts):
            add("email_1_body", "wrong_name", f"never mentions {lead.company_name}")

    li, em = variables.get("li_msg_1"), variables.get("email_1_body")
    if li and em and _opener(li) and _opener(li) == _opener(em):
        add("email_1_body", "other", "opens with the same sentence as li_msg_1")
    return issues
