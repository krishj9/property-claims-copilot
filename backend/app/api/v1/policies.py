from typing import List
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel

from app.db.session import get_db
from app.auth import TenantContext, get_current_tenant_context
from app.services.policy_service import PolicyService

router = APIRouter(prefix="/policies", tags=["policies"])

class PolicySnapshotResponse(BaseModel):
    policyId: str
    version: str
    carrierId: str
    effectiveFrom: str
    effectiveTo: str
    documentIds: List[str]

@router.get("", response_model=List[PolicySnapshotResponse])
async def list_policies(
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    policies = await PolicyService.list_policies(db, ctx.tenant_id)
    return [
        PolicySnapshotResponse(
            policyId=p.policy_id,
            version=p.version,
            carrierId=p.carrier_id,
            effectiveFrom=p.effective_from.isoformat(),
            effectiveTo=p.effective_to.isoformat(),
            documentIds=p.document_ids,
        )
        for p in policies
    ]
