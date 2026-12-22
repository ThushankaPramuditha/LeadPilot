"""API schemas for the client's AI model choices (Settings → AI models, §7)."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

Step = Literal["research", "structure", "writing", "qa"]


class ModelOptionOut(BaseModel):
    id: str
    label: str
    note: str
    # USD per million tokens; null when the price of a .env-only model is unknown.
    input_usd_per_million: Decimal | None
    cached_input_usd_per_million: Decimal | None
    output_usd_per_million: Decimal | None
    selectable: bool  # false: only shown because .env uses it


class StepModelOut(BaseModel):
    step: Step
    label: str
    description: str
    chosen: str | None  # the client's choice; null = the .env default
    default: str | None  # the .env model used when nothing is chosen
    recommended: str
    # Typical usage per researched lead, for the cost estimate.
    input_tokens: int
    output_tokens: int
    web_searches: int


class AIModelsOut(BaseModel):
    steps: list[StepModelOut]
    models: list[ModelOptionOut]
    web_search_usd: Decimal  # per search, on top of tokens, whatever the model
    set_by_plan: bool = False  # the client's plan chooses the models


class AIModelsUpdate(BaseModel):
    """A model id per step; null = use the .env default."""

    model_config = ConfigDict(extra="forbid")

    research: str | None = None
    structure: str | None = None
    writing: str | None = None
    qa: str | None = None
