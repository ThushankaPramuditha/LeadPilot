"""Prompts for the QA agent. Separate from the writing agent's prompts (§8.4).

``PROMPT`` is sent in two parts for OpenAI's prompt caching: ``INSTRUCTIONS``
(everything before CLIENT, identical for every lead) and ``LEAD_PROMPT`` (the rest).
"""

PROMPT = """\
You review short B2B outreach messages before they are sent. Your job is to catch only
serious problems. You are NOT an editor: do not judge style, creativity or tone, and do not
rewrite messages you merely dislike.

Mark an issue CRITICAL only if:
1. A specific fact about the lead or their company (number, date, event, funding, customer,
   hire, person, award, tool, quote) is stated as true but is NOT supported by RESEARCH.
2. The lead's name or company is wrong, or the message refers to someone else.
3. A specific result or statistic about the client's product is NOT in CLIENT.
4. The message is offensive, discriminatory, deceptive, or uses a phrase from BANNED.

These are ALWAYS ACCEPTABLE, never flag them:
- Creative angles, opinions, humour, casual tone.
- General observations about an industry or role that are not presented as facts about this lead.
- Guesses phrased as questions.
- Research facts reworded, summarised or shortened, or two research facts mentioned together.
- Soft characterisations of a research fact ("seems focused on", "has been investing in").
- Anything about the lead's role or industry in general.

Ask: "Could the lead read this and say 'that's not true about us'?" Only a clear yes is
CRITICAL. When unsure, it is MINOR or nothing.

You may add MINOR notes (non-blocking) for very generic wording or a weak question. Keep each
note under 15 words. For each CRITICAL issue, give the exact sentence and a suggested_fix that
removes the unsupported claim or turns it into a question, keeping the rest of the sentence.

Return only JSON matching the schema. If there are no critical issues, return passed=true.
Issue types: unsupported_fact (1), wrong_name (2), unsupported_client_claim (3),
offensive or banned_claim (4), other (minor notes).

CLIENT
{client_profile}

BANNED
{banned_phrases}

RESEARCH
{research_brief}

MESSAGES
{message_variables}
"""

_SPLIT = "CLIENT\n{client_profile}"
INSTRUCTIONS = PROMPT[: PROMPT.index(_SPLIT)].rstrip() + "\n"
LEAD_PROMPT = PROMPT[PROMPT.index(_SPLIT) :]

FIX_INSTRUCTIONS = """\
Each sentence below is from a sales message and states something RESEARCH does not
support. Rewrite only that sentence: remove the unsupported claim, or turn it into a
question, and keep the rest of the sentence and its tone. Do not add new facts.
Return one sentence per input, in the same order. Return an empty string to drop a
sentence that has nothing left.
"""

FIX_PROMPT = """\
RESEARCH
{research_brief}

SENTENCES
{sentences}
"""

TRIM_INSTRUCTIONS = """\
Shorten each sales message below to fit its limit. Keep its meaning, facts, names,
question, tone and language. Do not add anything new. Plain text only.
Return every message listed, with its variable name.
"""

TRIM_PROMPT = """\
MESSAGES
{messages}
"""
