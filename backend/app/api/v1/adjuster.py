from typing import List, Literal, Optional, Dict, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import TenantContext, ProblemException, require_adjuster
from app.db.session import get_db
from app.db.models import Claim, CoverageAssessment, FraudAssessment, ClaimAnalysisDraft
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


@router.get("/claims/{claim_id}/analysis")
async def get_claim_analysis(
    claim_id: str,
    ctx: TenantContext = Depends(require_adjuster),
    db: AsyncSession = Depends(get_db),
):
    """Adjuster-only analytical package endpoint: returns evidence-backed coverage findings,
    internal fraud screening, and proposed customer resolution draft."""
    claim = (
        await db.execute(
            select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.claim_id == claim_id)
        )
    ).scalars().first()
    if not claim:
        raise ProblemException(status=404, code="CLAIM_NOT_FOUND", title="Claim Not Found", detail="Claim not found")

    cov = (
        await db.execute(
            select(CoverageAssessment).where(
                CoverageAssessment.tenant_id == ctx.tenant_id,
                CoverageAssessment.claim_id == claim_id,
                CoverageAssessment.claim_version == claim.version,
            )
        )
    ).scalars().first()

    fraud = (
        await db.execute(
            select(FraudAssessment).where(
                FraudAssessment.tenant_id == ctx.tenant_id,
                FraudAssessment.claim_id == claim_id,
                FraudAssessment.claim_version == claim.version,
            )
        )
    ).scalars().first()

    draft = (
        await db.execute(
            select(ClaimAnalysisDraft).where(
                ClaimAnalysisDraft.tenant_id == ctx.tenant_id,
                ClaimAnalysisDraft.claim_id == claim_id,
                ClaimAnalysisDraft.claim_version == claim.version,
            )
        )
    ).scalars().first()

    return {
        "claimId": claim.claim_id,
        "claimVersion": claim.version,
        "status": claim.status,
        "coverageAssessment": {
            "assessmentId": cov.assessment_id,
            "verdict": cov.verdict,
            "confidence": cov.confidence,
            "citedClauses": cov.cited_clauses,
            "precedenceApplied": cov.precedence_applied,
            "abstentionReason": cov.abstention_reason,
        } if cov else None,
        "fraudAssessment": {
            "assessmentId": fraud.assessment_id,
            "tabularScore": fraud.tabular_score,
            "calibratedProbability": fraud.calibrated_probability,
            "riskBand": fraud.risk_band,
            "signals": fraud.signals,
            "entityMatches": fraud.entity_matches,
            "limitations": fraud.limitations,
        } if fraud else None,
        "customerDraft": {
            "draftId": draft.draft_id,
            "recommendedOutcome": draft.recommended_outcome,
            "summary": draft.summary,
            "highlightedClauses": draft.highlighted_clauses,
            "fullRationale": draft.full_rationale,
            "nextSteps": draft.next_steps,
        } if draft else None,
    }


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
