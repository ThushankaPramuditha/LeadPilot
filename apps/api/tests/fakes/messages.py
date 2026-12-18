"""Message drafts for writing/QA tests: a clean set for a lead named Ana at Northwind."""

import copy
from typing import Any

LINKEDIN = {
    "li_invite": "Hi Ana, saw Northwind's Series B news. Would be glad to connect.",
    "li_msg_1": "Thanks for connecting, Ana. With the new SDR hires at Northwind, "
    "is pipeline coverage a focus this quarter? Happy to share what worked for peers.",
    "li_followup_1": "One idea: teams scaling SDRs often start with tighter targeting.",
    "li_followup_2": "Should I close the loop here, Ana?",
}
EMAIL = {
    "email_1_subject": "Northwind's SDR ramp",
    "email_1_body": "Hi Ana,\n\nCongrats on the Series B. As Northwind adds SDRs, "
    "how are you keeping their pipeline full? We help SaaS sales teams with that.\n\n"
    "Worth a short call?",
    "email_2_body": "Hi Ana, a quick follow-up with one idea for new SDRs.",
    "email_3_body": "Hi Ana, I'll stop here. If pipeline becomes a priority, I'm around.",
}


def draft(linkedin: bool = True, email: bool = True, **changes: str) -> dict[str, Any]:
    """A ``MessageDraft`` payload; ``changes`` overrides single variables."""
    li = copy.deepcopy(LINKEDIN) if linkedin else None
    em = copy.deepcopy(EMAIL) if email else None
    for name, text in changes.items():
        (li if name.startswith("li_") else em)[name] = text  # type: ignore[index]
    return {"linkedin": li, "email": em}


def flat(**changes: str) -> dict[str, str]:
    d = draft(**changes)
    return {**d["linkedin"], **d["email"]}
