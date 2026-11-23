from typing import List, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import TenantContext, require_adjuster
from app.db.session import get_db
from app.services.review_service import ReviewService

router = APIRouter(prefix="/adjuster", tags=["adjuster"])


class CitedClause(BaseModel):
    clauseId: str
    excerpt: str
    explanation: str


class ApproveClaimRequest(BaseModel):
    claimVersion: int
    outcome: Literal["approved", "partially_approved", "denied"]
    summary: str = Field(min_length=1)
    citedClauses: List[CitedClause] = Field(max_length=2)
    nextSteps: List[str]


@router.post("/claims/{claim_id}/approve")
async def approve_claim(
    claim_id: str,
    payload: ApproveClaimRequest,
    ctx: TenantContext = Depends(require_adjuster),
    db: AsyncSession = Depends(get_db),
):
    return await ReviewService.approve_claim(
        db=db,
        ctx=ctx,
        claim_id=claim_id,
        claim_version=payload.claimVersion,
        outcome=payload.outcome,
        summary=payload.summary,
        cited_clauses=[c.model_dump() for c in payload.citedClauses],
        next_steps=payload.nextSteps,
    )
