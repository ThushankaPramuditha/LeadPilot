"""Deterministic QA checks, run in code before any LLM call (§8.4). Pure, no I/O.

Critical: a missing or empty variable, template leftovers, a wrong or misspelled lead
or company name, a phrase from the client's banned list, a LinkedIn note over the
platform limit (LI_INVITE_MAX_CHARS).
Minor: over or under the length limits (over → QA's one trim call), a subject not in
lowercase, automated-sounding phrases, exclamation marks, decorative long dashes, the
same opener on LinkedIn and email.
"""

import re
from difflib import SequenceMatcher

from app.agents.qa.schemas import IssueType, QAIssue, Severity
from app.agents.text import word_count
from app.agents.writing.schemas import (
    CHAR_LIMITS,
    WORD_LIMITS,
    MessageVariables,
    WritingClient,
    WritingLead,
)

# Phrases that make a message sound automated (the writer's AVOID list). Minor only.
AVOID_PHRASES: tuple[str, ...] = (
    "i hope this finds you well",
    "i hope this email finds you well",
    "i came across your profile",
    "i wanted to reach out",
    "i'd love to connect",
    "touching base",
    "circling back",
    "just following up",
    "following up on my last",
    "bumping this",
    "synergy",
    "leverage",
    "game-changer",
    "game changer",
    "revolutionize",
    "cutting-edge",
    "supercharge",
    "seamless",
)
_AVOID_WORDS = re.compile(r"\bunlock(s|ing)?\b", re.IGNORECASE)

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
_CAPITALISED = re.compile(r"\b[A-Z][\w'-]*")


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


def misspelled_company(text: str, company: str) -> str | None:
    """A near-miss of the company name in ``text`` (e.g. "Nortwind"), or None."""
    key = company_key(company)
    if len(key) < 5:
        return None  # too short to tell a typo from another word
    size = len(key.split())
    words = _norm(text).split()
    for i in range(len(words) - size + 1):
        window = " ".join(words[i : i + size])
        if window == key or window.rstrip("s") == key:
            continue
        if SequenceMatcher(None, window, key).ratio() >= 0.85:
            return window
    return None


def run_checks(
    variables: MessageVariables,
    expected: tuple[str, ...],
    lead: WritingLead,
    client: WritingClient,
    li_invite_max: int,
) -> list[QAIssue]:
    issues: list[QAIssue] = []

    def add(variable: str, type_: IssueType, severity: Severity, detail: str) -> None:
        issues.append(QAIssue(variable=variable, type=type_, severity=severity, detail=detail))

    for name in expected:
        if not variables.get(name, "").strip():
            add(name, "empty", "critical", "missing or empty")
    for name in variables:
        if name not in expected:
            add(name, "other", "critical", "not expected for this lead's channels")

    names = {w.casefold() for p in (lead.first_name, lead.last_name) if p for w in p.split()}
    names |= {w.casefold() for p in (lead.company_name, client.name) if p for w in p.split()}
    first = lead.first_name.split()[0].casefold() if lead.first_name else None

    for name, text in variables.items():
        if not text.strip():
            continue
        if (m := _PLACEHOLDER.search(text)) is not None:
            add(name, "placeholder", "critical", f"template leftover {m.group(0)!r}")

        if name in CHAR_LIMITS and len(text) > CHAR_LIMITS[name]:
            add(
                name,
                "too_long",
                "minor",
                f"{len(text)} characters; the limit is {CHAR_LIMITS[name]}",
            )
        if name == "li_invite" and len(text) > li_invite_max:
            add(
                name,
                "too_long",
                "critical",
                f"over LinkedIn's {li_invite_max}-character note limit",
            )
        if name in WORD_LIMITS:
            low, high = WORD_LIMITS[name]
            words = word_count(text)
            if words > high:
                add(name, "too_long", "minor", f"{words} words; the limit is {low}-{high}")
            elif words < low:
                add(name, "too_short", "minor", f"{words} words; aim for {low}-{high}")
        if name == "email_1_subject":
            upper = [w for w in _CAPITALISED.findall(text) if w.casefold() not in names]
            if upper:
                add(name, "other", "minor", "subject should be lowercase except names")

        lowered = text.casefold()
        for phrase in client.banned_phrases:
            if phrase.strip() and phrase.casefold().strip() in lowered:
                add(name, "banned_claim", "critical", f"uses the banned phrase {phrase!r}")
        for phrase in AVOID_PHRASES:
            if phrase in lowered:
                add(name, "avoid_phrase", "minor", f"sounds automated: {phrase!r}")
        if _AVOID_WORDS.search(text):
            add(name, "avoid_phrase", "minor", "sounds automated: 'unlock'")
        if "!" in text:
            add(name, "avoid_phrase", "minor", "exclamation mark")
        if "—" in text:
            add(name, "avoid_phrase", "minor", "decorative long dash")

        greeting = _GREETING.match(text)
        if greeting and first and greeting.group(1).casefold() != first:
            add(
                name,
                "wrong_name",
                "critical",
                f"greets {greeting.group(1)!r}, not {lead.first_name!r}",
            )
        if lead.company_name and (typo := misspelled_company(text, lead.company_name)):
            add(
                name,
                "wrong_name",
                "critical",
                f"{typo!r} looks like a misspelling of {lead.company_name!r}",
            )

    li, em = variables.get("li_msg_1"), variables.get("email_1_body")
    if li and em and _opener(li) and _opener(li) == _opener(em):
        add("email_1_body", "other", "minor", "opens with the same sentence as li_msg_1")
    return issues
