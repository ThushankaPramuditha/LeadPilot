"""QA agent (QA-01–04, §8.4): messages → (possibly fixed) messages + ``QAResult``.

1. Deterministic checks in code (``checks.run_checks``). Over a length limit → one
   cheap trim call for those variables, then the checks again. A critical check
   (placeholder, wrong name, banned phrase, empty) stops here: no LLM call.
2. LLM review (MODEL_QA, QA_MAX_OUTPUT_TOKENS): critical issues and minor notes only.
3. Each critical unsupported fact or client claim is fixed by rewriting only that
   sentence: the reviewer's ``suggested_fix``, or, when it gave none, one cheap call
   for all such sentences. Then the deterministic checks run again (no LLM).
4. ``passed`` = no critical issue left. Anything left goes back to the writer for a
   rewrite, at most twice (``services.messages.write_and_check``), then to human
   review.

``fix=False`` (human edits) reports issues but never changes the text.
"""

import json
import re
from dataclasses import dataclass, field

from app.agents.llm import CostTracker, LLMClient, call_structured, require_model
from app.agents.qa import prompts
from app.agents.qa.checks import run_checks
from app.agents.qa.schemas import (
    CRITICAL_TYPES,
    FIXABLE_TYPES,
    FixedSentences,
    QAIssue,
    QAResult,
    QAReview,
    TrimmedMessages,
    open_criticals,
)
from app.agents.research.schemas import ResearchBrief
from app.agents.text import word_count
from app.agents.writing.agent import brief_json, client_profile
from app.agents.writing.schemas import (
    CHAR_LIMITS,
    WORD_LIMITS,
    MessageVariables,
    WritingClient,
    WritingLead,
)
from app.config import get_settings


@dataclass
class QAOutcome:
    variables: MessageVariables  # after any trim and sentence fixes
    result: QAResult
    llm_calls: list[str] = field(default_factory=list)


def _limit_text(variable: str) -> str:
    if variable in CHAR_LIMITS:
        return f"at most {CHAR_LIMITS[variable]} characters"
    low, high = WORD_LIMITS[variable]
    return f"{low}-{high} words"


def _span(text: str, sentence: str) -> tuple[int, int] | None:
    """Where ``sentence`` is in ``text``: exact, else ignoring whitespace differences."""
    sentence = sentence.strip()
    if not sentence:
        return None
    if (at := text.find(sentence)) >= 0:
        return at, at + len(sentence)
    words = sentence.split()
    match = re.search(r"\s+".join(re.escape(w) for w in words), text)
    return (match.start(), match.end()) if match else None


_SENTENCE = re.compile(r"[^.!?\n]+[.!?]*")
_WORD = re.compile(r"\w+")


def _closest_sentence(text: str, quoted: str, *, min_overlap: float = 0.6) -> str | None:
    """The sentence of ``text`` the reviewer meant when its quote is not exact (it
    paraphrased, fixed a typo or dropped a word): the one sharing most of its words."""
    wanted = set(_WORD.findall(quoted.lower()))
    if not wanted:
        return None
    best, score = None, 0.0
    for match in _SENTENCE.finditer(text):
        candidate = match.group().strip()
        words = set(_WORD.findall(candidate.lower()))
        if not words:
            continue
        overlap = len(wanted & words) / len(wanted | words)
        if overlap > score:
            best, score = candidate, overlap
    return best if score >= min_overlap else None


def _locate(issue: QAIssue, variables: MessageVariables) -> bool:
    """Point ``issue.sentence`` at text that is really in the message; False if none."""
    text = variables.get(issue.variable)
    if not text or not issue.sentence:
        return False
    if _span(text, issue.sentence):
        return True
    closest = _closest_sentence(text, issue.sentence)
    if closest is None:
        return False
    issue.sentence = closest
    issue.suggested_fix = None  # written for the quote, not this sentence: fix it again
    return True


def _replace(text: str, span: tuple[int, int], new: str) -> str:
    out = text[: span[0]] + new.strip() + text[span[1] :]
    return re.sub(r"[ \t]{2,}", " ", out).strip()


async def _trim(
    variables: MessageVariables,
    names: list[str],
    costs: CostTracker,
    client: LLMClient | None,
) -> MessageVariables:
    listed = "\n\n".join(
        f"{n} ({_limit_text(n)}):\n{variables[n]}" for n in names if n in variables
    )
    trimmed = await call_structured(
        require_model("model_qa"),
        prompts.TRIM_PROMPT.format(messages=listed),
        TrimmedMessages,
        "qa_trim",
        costs=costs,
        instructions=prompts.TRIM_INSTRUCTIONS,
        max_output_tokens=get_settings().writer_max_output_tokens,
        client=client,
    )
    out = dict(variables)
    for item in trimmed.messages:
        if item.variable in names and item.text.strip():
            out[item.variable] = item.text.strip()
    return out


_FIX_SLACK_WORDS = 8


def _specific_terms(sentence: str, lead: WritingLead, seller: WritingClient) -> set[str]:
    """Names and numbers in a sentence: capitalised words (not the first word) and
    anything with a digit, without the lead's, company's and client's own names."""
    known = " ".join(
        p for p in (lead.first_name, lead.last_name, lead.company_name, seller.name) if p
    )
    own = {t.lower() for t in _WORD.findall(known)}
    terms = set()
    for n, token in enumerate(_WORD.findall(sentence)):
        if any(c.isdigit() for c in token) or (n > 0 and token[0].isupper()):
            if token.lower() not in own:
                terms.add(token.lower())
    return terms


def supported_by_brief(
    sentence: str, brief: ResearchBrief, lead: WritingLead, seller: WritingClient
) -> bool:
    """True when the sentence names something specific and every name and number in it
    is in the research brief: the reviewer called a researched fact unsupported. A
    sentence with no names or numbers is left to the reviewer."""
    terms = _specific_terms(sentence, lead, seller)
    if not terms:
        return False
    in_brief = {t.lower() for t in _WORD.findall(brief.model_dump_json())}
    return terms <= in_brief


async def _fix_sentences(
    variables: MessageVariables,
    issues: list[QAIssue],
    brief: ResearchBrief,
    costs: CostTracker,
    client: LLMClient | None,
) -> tuple[MessageVariables, bool]:
    """Rewrite only the sentences with unsupported claims. Returns (variables, called)."""
    targets = [
        i
        for i in issues
        if i.severity == "critical" and i.type in FIXABLE_TYPES and _locate(i, variables)
    ]
    for issue in targets:
        # A "fix" much longer than its sentence is a rewritten message, not a sentence:
        # pasting it in would duplicate text. Ask the fix call for a sentence instead.
        if issue.suggested_fix is not None and issue.sentence is not None:
            if word_count(issue.suggested_fix) > word_count(issue.sentence) + _FIX_SLACK_WORDS:
                issue.suggested_fix = None
    missing = [i for i in targets if i.suggested_fix is None]
    called = False
    if missing:
        fixed = await call_structured(
            require_model("model_qa"),
            prompts.FIX_PROMPT.format(
                research_brief=brief_json(brief),
                sentences="\n".join(f"{n + 1}. {i.sentence}" for n, i in enumerate(missing)),
            ),
            FixedSentences,
            "qa_fix",
            costs=costs,
            instructions=prompts.FIX_INSTRUCTIONS,
            max_output_tokens=get_settings().qa_max_output_tokens,
            client=client,
        )
        called = True
        for issue, sentence in zip(missing, fixed.sentences, strict=False):
            issue.suggested_fix = sentence
    out = dict(variables)
    for issue in targets:
        if issue.suggested_fix is None or issue.sentence is None:
            continue  # the fix call returned fewer sentences: stays critical
        span = _span(out[issue.variable], issue.sentence)
        if span is None:
            continue  # an earlier fix changed this sentence already
        out[issue.variable] = _replace(out[issue.variable], span, issue.suggested_fix)
        issue.fixed = True
    return out, called


async def review_messages(
    variables: MessageVariables,
    expected: tuple[str, ...],
    lead: WritingLead,
    seller: WritingClient,
    brief: ResearchBrief,
    *,
    costs: CostTracker,
    client: LLMClient | None = None,
    fix: bool = True,
) -> QAOutcome:
    settings = get_settings()
    calls: list[str] = []

    def checks(current: MessageVariables) -> list[QAIssue]:
        return run_checks(current, expected, lead, seller, settings.li_invite_max_chars)

    # 1. deterministic checks, one trim call for anything over a limit
    issues = checks(variables)
    trimmed: list[str] = []
    long = sorted({i.variable for i in issues if i.type == "too_long" and i.variable in variables})
    if fix and long:
        variables = await _trim(variables, long, costs, client)
        calls.append("qa_trim")
        trimmed = long
        issues = checks(variables)
    if open_criticals(issues):
        return QAOutcome(
            variables, QAResult(passed=False, issues=issues, stage="checks", trimmed=trimmed), calls
        )

    # 2. LLM review: critical issues and minor notes only
    review = await call_structured(
        require_model("model_qa"),
        prompts.LEAD_PROMPT.format(
            client_profile=client_profile(seller, banned=False),
            banned_phrases=", ".join(p for p in seller.banned_phrases if p) or "(none)",
            research_brief=brief_json(brief),
            message_variables=json.dumps(variables, indent=1, ensure_ascii=False),
        ),
        QAReview,
        "qa_review",
        costs=costs,
        instructions=prompts.INSTRUCTIONS,
        max_output_tokens=settings.qa_max_output_tokens,
        client=client,
    )
    calls.append("qa_review")
    found = [
        QAIssue(
            variable=i.variable,
            type=i.type,
            # Only the critical types can block; anything else the model calls critical
            # is a note (the reviewer is not an editor).
            severity="critical"
            if i.severity == "critical" and i.type in CRITICAL_TYPES
            else "minor",
            detail=i.detail,
            sentence=i.sentence or None,
            suggested_fix=i.suggested_fix if i.severity == "critical" else None,
        )
        for i in review.issues
        if i.variable in variables or i.variable == ""
    ]
    # Cross-check in code: a fact whose names and numbers are all in the brief is a
    # research fact, whatever the reviewer says. It is a note, and the text stays.
    for issue in found:
        if (
            issue.severity == "critical"
            and issue.type == "unsupported_fact"
            and issue.sentence
            and supported_by_brief(issue.sentence, brief, lead, seller)
        ):
            issue.severity = "minor"
            issue.suggested_fix = None
            issue.detail = f"{issue.detail} (names and numbers checked: all in the research)"

    # 3. fix unsupported claims sentence by sentence, then re-check in code only; a fix
    # that pushed a message over its limit gets one trim
    fixed_count = 0
    if fix and open_criticals(found):
        variables, called = await _fix_sentences(variables, found, brief, costs, client)
        if called:
            calls.append("qa_fix")
        fixed_count = sum(1 for i in found if i.fixed)
        if fixed_count:
            recheck = checks(variables)
            long = sorted(
                {i.variable for i in recheck if i.type == "too_long" and i.variable in variables}
            )
            if long:
                variables = await _trim(variables, long, costs, client)
                calls.append("qa_trim")
                trimmed = sorted({*trimmed, *long})
                recheck = checks(variables)
            seen = {(i.variable, i.type, i.detail) for i in issues}
            issues += [i for i in recheck if (i.variable, i.type, i.detail) not in seen]

    all_issues = issues + found
    result = QAResult(
        passed=not open_criticals(all_issues),
        issues=all_issues,
        stage="llm",
        trimmed=trimmed,
        fixed=fixed_count,
    )
    return QAOutcome(variables, result, calls)
