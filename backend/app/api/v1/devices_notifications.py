from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import TenantContext, get_current_tenant_context
from app.db.session import get_db
from app.services.idempotency_service import IdempotencyService

router = APIRouter(tags=["devices-and-notifications"])


class DevicePreferences(BaseModel):
    statusUpdates: bool
    requests: bool
    resolutions: bool


class DeviceRegistration(BaseModel):
    installationId: str
    pushToken: Optional[str] = None
    platform: Literal["ios", "android"]
    preferences: Optional[DevicePreferences] = None


async def _idempotent(db, ctx, key, fingerprint_payload, body, status=200):
    fp = IdempotencyService.fingerprint(fingerprint_payload)

    async def work():
        return body, status

    result, code = await IdempotencyService.run(db, ctx, key, fp, work)
    return JSONResponse(status_code=code, content=result)


@router.put("/devices/{installation_id}")
async def register_device(
    installation_id: str,
    payload: DeviceRegistration,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16),
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    body = {
        "installationId": installation_id,
        "pushToken": payload.pushToken,
        "platform": payload.platform,
        "preferences": payload.preferences.model_dump()
        if payload.preferences
        else {"statusUpdates": True, "requests": True, "resolutions": True},
    }
    return await _idempotent(
        db, ctx, idempotency_key, {"op": "register_device", "id": installation_id, **payload.model_dump()}, body
    )


@router.delete("/devices/{installation_id}")
async def unregister_device(
    installation_id: str,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16),
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    return await _idempotent(
        db, ctx, idempotency_key, {"op": "unregister_device", "id": installation_id}, {"removed": True}
    )


@router.get("/notifications")
async def list_notifications(ctx: TenantContext = Depends(get_current_tenant_context)):
    return []


@router.put("/notifications/{notification_id}/read")
async def mark_notification_read(
    notification_id: str,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16),
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    body = {
        "notificationId": notification_id,
        "kind": "status",
        "claimId": "clm_mock",
        "createdAt": "2026-11-22T00:00:00Z",
        "read": True,
    }
    return await _idempotent(
        db, ctx, idempotency_key, {"op": "mark_notification_read", "id": notification_id}, body
    )
