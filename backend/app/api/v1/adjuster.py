from typing import List, Literal, Optional, Dict, Any

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.a2a.client import A2AClient
from app.auth import TenantContext, ProblemException, require_adjuster
from app.db.session import get_db
from app.db.models import Claim, CoverageAssessment, FraudAssessment, ClaimAnalysisDraft
from app.services.inspection_service import InspectionService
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


class OverrideClaimRequest(ApproveClaimRequest):
    overrideReason: str = Field(min_length=10, max_length=512)


class SiuReferRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=512)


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


@router.post("/claims/{claim_id}/override")
async def override_claim_decision(
    claim_id: str,
    payload: OverrideClaimRequest,
    ctx: TenantContext = Depends(require_adjuster),
    db: AsyncSession = Depends(get_db),
):
    return await ReviewService.override_decision(
        db=db,
        ctx=ctx,
        claim_id=claim_id,
        claim_version=payload.claimVersion,
        outcome=payload.outcome,
        summary=payload.summary,
        cited_clauses=[c.model_dump() for c in payload.citedClauses],
        next_steps=payload.nextSteps,
        override_reason=payload.overrideReason,
    )


@router.post("/claims/{claim_id}/siu-refer")
async def refer_claim_to_siu(
    claim_id: str,
    payload: SiuReferRequest,
    ctx: TenantContext = Depends(require_adjuster),
    db: AsyncSession = Depends(get_db),
):
    return await ReviewService.refer_to_siu(
        db=db,
        ctx=ctx,
        claim_id=claim_id,
        reason=payload.reason,
    )


class RequestInspectionPayload(BaseModel):
    partnerId: str = Field(default="partner_acme_inspect", min_length=1)
    instructions: str = Field(min_length=1, max_length=4000)
    evidenceIds: List[str] = Field(min_length=1)
    timeoutSeconds: int = Field(default=120, ge=1, le=600)
    simulationMode: Optional[str] = None


def _get_a2a_client(request: Request) -> A2AClient:
    # In-process ASGI transport lets the local simulated partner run cleanly in dev/tests
    return A2AClient(transport=httpx.ASGITransport(app=request.app))


@router.post("/claims/{claim_id}/inspections")
async def create_claim_inspection(
    claim_id: str,
    payload: RequestInspectionPayload,
    request: Request,
    ctx: TenantContext = Depends(require_adjuster),
    db: AsyncSession = Depends(get_db),
):
    return await InspectionService.request_inspection(
        db=db,
        ctx=ctx,
        claim_id=claim_id,
        partner_id=payload.partnerId,
        instructions=payload.instructions,
        evidence_ids=payload.evidenceIds,
        a2a_client=_get_a2a_client(request),
        simulation_mode=payload.simulationMode,
        timeout_seconds=payload.timeoutSeconds,
    )


@router.get("/claims/{claim_id}/inspections")
async def list_claim_inspections(
    claim_id: str,
    ctx: TenantContext = Depends(require_adjuster),
    db: AsyncSession = Depends(get_db),
):
    return await InspectionService.list_inspections(db=db, ctx=ctx, claim_id=claim_id)


@router.post("/claims/{claim_id}/inspections/{request_id}/poll")
async def poll_claim_inspection(
    claim_id: str,
    request_id: str,
    request: Request,
    forceComplete: bool = False,
    ctx: TenantContext = Depends(require_adjuster),
    db: AsyncSession = Depends(get_db),
):
    return await InspectionService.poll_inspection(
        db=db,
        ctx=ctx,
        request_id=request_id,
        a2a_client=_get_a2a_client(request),
        extra_params={"forceComplete": forceComplete} if forceComplete else None,
    )


@router.post("/claims/{claim_id}/inspections/{request_id}/cancel")
async def cancel_claim_inspection(
    claim_id: str,
    request_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_adjuster),
    db: AsyncSession = Depends(get_db),
):
    return await InspectionService.cancel_inspection(
        db=db,
        ctx=ctx,
        request_id=request_id,
        a2a_client=_get_a2a_client(request),
    )
