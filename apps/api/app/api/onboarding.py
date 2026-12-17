"""POST /onboarding/draft (ONB-02): website -> editable profile draft. Not saved."""

from fastapi import APIRouter

from app.core.tenancy import AdminTenant
from app.schemas.onboarding import DraftRequest, DraftResponse, SourceOut
from app.services import onboarding as onboarding_service

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


@router.post("/draft", response_model=DraftResponse)
async def draft(body: DraftRequest, ctx: AdminTenant) -> DraftResponse:
    """Researches the website with web search; can take a minute."""
    result = await onboarding_service.draft_from_website(ctx, str(body.website_url))
    return DraftResponse(
        draft=result.draft,
        sources=[SourceOut(url=s.url, title=s.title) for s in result.sources],
    )
