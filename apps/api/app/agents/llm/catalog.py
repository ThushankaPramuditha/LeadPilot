"""The models a client can choose for each pipeline step, and what a lead typically
costs with them (§7). Prices come from ``costs.PRICES``.

Typical usage is per researched lead with the current prompts: web search results
are billed as input tokens, and every output figure includes reasoning tokens. They
are estimates for choosing a model; real spend is in ``cost_records``.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.agents.llm.costs import WEB_SEARCH_USD_PER_CALL, TokenUsage, price_for, token_cost

STEPS: tuple[str, ...] = ("research", "structure", "writing", "qa")


@dataclass(frozen=True)
class ModelOption:
    id: str
    label: str
    note: str


MODEL_OPTIONS: tuple[ModelOption, ...] = (
    ModelOption("gpt-5.4", "GPT-5.4", "Most capable. Best writing quality; the most expensive."),
    ModelOption(
        "gpt-5.4-mini", "GPT-5.4 mini", "Close to GPT-5.4 on facts and checks, about 70% cheaper."
    ),
    ModelOption("gpt-5.4-nano", "GPT-5.4 nano", "Cheapest. Fine for simple, structured steps."),
)
MODEL_IDS = frozenset(m.id for m in MODEL_OPTIONS)


@dataclass(frozen=True)
class StepInfo:
    step: str
    label: str
    description: str
    recommended: str
    input_tokens: int
    output_tokens: int
    web_searches: int  # billed per search on top of tokens, whatever the model


STEP_INFO: dict[str, StepInfo] = {
    "research": StepInfo(
        "research",
        "Research",
        "One web search per lead about the company and the person. Search results are "
        "read as input, so this is the largest step.",
        "gpt-5.4-mini",
        9000,
        700,
        3,
    ),
    "structure": StepInfo(
        "structure",
        "Research brief",
        "Turns the research notes into a short brief. A simple step: the cheapest model "
        "does it well.",
        "gpt-5.4-nano",
        2000,
        400,
        0,
    ),
    "writing": StepInfo(
        "writing",
        "Writing",
        "Writes the LinkedIn and email messages. The step where quality shows most.",
        "gpt-5.4",
        2500,
        600,
        0,
    ),
    "qa": StepInfo(
        "qa",
        "Quality check",
        "Checks the messages for invented facts and wrong names, and fixes single sentences.",
        "gpt-5.4-mini",
        2300,
        250,
        0,
    ),
}
RECOMMENDED: dict[str, str] = {s: STEP_INFO[s].recommended for s in STEPS}


def step_cost(step: str, model: str) -> Decimal | None:
    """Typical cost of one lead's ``step`` on ``model``; None when the price is unknown."""
    if price_for(model) is None:
        return None
    info = STEP_INFO[step]
    tokens = token_cost(model, TokenUsage(info.input_tokens, 0, info.output_tokens))
    return tokens + info.web_searches * WEB_SEARCH_USD_PER_CALL
