"""MessageVariables — the campaign variable contract (§10.1). Import it; never redefine."""

LINKEDIN_VARIABLES: tuple[str, ...] = ("li_invite", "li_msg_1", "li_followup_1", "li_followup_2")
EMAIL_VARIABLES: tuple[str, ...] = (
    "email_1_subject",
    "email_1_body",
    "email_2_body",
    "email_3_body",
)
ALL_VARIABLES: tuple[str, ...] = LINKEDIN_VARIABLES + EMAIL_VARIABLES
