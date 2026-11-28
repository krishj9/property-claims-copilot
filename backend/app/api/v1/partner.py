from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import TenantContext, require_partner
from app.db.session import get_db
from app.services.delegation_service import DelegationService

router = APIRouter(prefix="/partner", tags=["partner"])


@router.get("/evidence/{access_ref}")
async def redeem_partner_evidence(
    access_ref: str,
    ctx: TenantContext = Depends(require_partner),
    db: AsyncSession = Depends(get_db),
):
    """Claim-scoped, time-bounded evidence redemption for authenticated allowlisted partners."""
    return await DelegationService.redeem_access_reference(db, ctx, access_ref)
