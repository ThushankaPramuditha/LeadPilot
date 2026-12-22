"""Message drafts for writing/QA tests: a clean set for a lead named Ana at Northwind,
within every length limit (§8.3) and free of avoid-list phrases."""

import copy
from typing import Any

LINKEDIN = {
    "li_invite": "Hi Ana, saw Northwind's Series B news and the SDR hiring push. "
    "Would be good to connect.",
    "li_msg_1": "Thanks for connecting, Ana. Guessing pipeline coverage is a big focus with "
    "the new SDR hires at Northwind? We help SaaS sales teams keep new reps busy with "
    "accounts that fit. How are you handling ramp right now?",
    "li_followup_1": "One pattern we see: teams adding SDRs fast often fix targeting before "
    "adding tools. Is that on your radar?",
    "li_followup_2": "Happy to leave it here, Ana. If pipeline for the new team comes up, "
    "I'm around.",
}
EMAIL = {
    "email_1_subject": "northwind's sdr ramp",
    "email_1_body": "Hi Ana,\n\nCongrats on the Series B. With Northwind adding SDRs, I'm "
    "guessing keeping their calendars full is near the top of the list. Most teams solve "
    "that with more lists and more tools. We help SaaS sales teams send new reps only "
    "accounts that fit, so ramp time drops without extra headcount.\n\nWould it help to "
    "compare notes on how you're ramping the new hires?",
    "email_2_body": "Ana, one more thought. New SDRs often spend their first month on "
    "accounts that never convert. A tighter target list fixes most of that. Worth a short "
    "chat next week?",
    "email_3_body": "I'll stop here, Ana. If ramping the new SDRs becomes a priority later, "
    "just reply and I'll send over a few ideas.",
}
ANGLES = {"linkedin": "guess about SDR ramp", "email": "Series B observation"}


def draft(linkedin: bool = True, email: bool = True, **changes: str) -> dict[str, Any]:
    """A ``MessageDraft`` payload; ``changes`` overrides single variables."""
    li = copy.deepcopy(LINKEDIN) | {"angle_used": ANGLES["linkedin"]} if linkedin else None
    em = copy.deepcopy(EMAIL) | {"angle_used": ANGLES["email"]} if email else None
    for name, text in changes.items():
        (li if name.startswith("li_") else em)[name] = text  # type: ignore[index]
    return {"linkedin": li, "email": em}


def flat(**changes: str) -> dict[str, str]:
    d = draft(**changes)
    return {
        k: v for group in (d["linkedin"], d["email"]) for k, v in group.items() if k != "angle_used"
    }


def review(*issues: dict[str, Any]) -> dict[str, Any]:
    """A ``QAReview`` payload; ``passed`` follows the issues' severities."""
    return {
        "passed": not any(i["severity"] == "critical" for i in issues),
        "issues": list(issues),
    }


def issue(
    variable: str,
    type_: str,
    severity: str,
    sentence: str = "",
    fix: str | None = None,
    detail: str = "detail",
) -> dict[str, Any]:
    return {
        "variable": variable,
        "type": type_,
        "severity": severity,
        "detail": detail,
        "sentence": sentence,
        "suggested_fix": fix,
    }
