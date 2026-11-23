from typing import Optional, List
from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, Field

from app.db.session import get_db
from app.auth import TenantContext, get_current_tenant_context
from app.services.claim_service import ClaimService
from app.services.review_service import ReviewService

router = APIRouter(prefix="/claims", tags=["claims"])

class SubmitClaimRequest(BaseModel):
    sessionId: str
    confirmedRevision: int
    attested: bool = Field(..., description="Must be true")
    evidenceIds: List[str]

@router.post("")
async def submit_claim(
    payload: SubmitClaimRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16),
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    body, status_code = await ClaimService.submit_claim(
        db=db,
        ctx=ctx,
        idempotency_key=idempotency_key,
        session_id=payload.sessionId,
        confirmed_revision=payload.confirmedRevision,
        attested=payload.attested,
        evidence_ids=payload.evidenceIds,
    )
    return JSONResponse(status_code=status_code, content=body)

@router.get("")
async def list_claims(
    cursor: Optional[str] = Query(None),
    limit: int = Query(20, ge=1, le=100),
    sessionId: Optional[str] = Query(None),
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    return await ClaimService.list_claims(
        db=db,
        ctx=ctx,
        cursor=cursor,
        limit=limit,
        session_id=sessionId,
    )

@router.get("/{claim_id}")
async def get_claim(
    claim_id: str,
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    return await ClaimService.get_claim(
        db=db,
        ctx=ctx,
        claim_id=claim_id,
    )

@router.get("/{claim_id}/outcome")
async def get_outcome(
    claim_id: str,
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    return await ReviewService.get_outcome(
        db=db,
        ctx=ctx,
        claim_id=claim_id,
    )

@router.get("/{claim_id}/requests")
async def list_requests(
    claim_id: str,
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    return await ClaimService.list_requests(db, ctx, claim_id)
