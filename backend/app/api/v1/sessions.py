from typing import Any, Optional

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import TenantContext, get_current_tenant_context
from app.db.session import get_db
from app.services.idempotency_service import IdempotencyService
from app.services.session_service import SessionService

router = APIRouter(prefix="/sessions", tags=["sessions"])


class CreateSessionRequest(BaseModel):
    policyId: str
    peril: Optional[str] = None
    lossDate: Optional[str] = None
    emergency: Optional[bool] = False


class AnswerRequest(BaseModel):
    clientTurnId: str
    inReplyTo: str
    text: Optional[str] = None
    slotId: Optional[str] = None
    value: Optional[Any] = None


@router.post("", status_code=201)
async def create_session(
    payload: CreateSessionRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16),
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    fp = IdempotencyService.fingerprint({"op": "create_session", **payload.model_dump()})

    async def work():
        body = await SessionService.create_session(
            db=db,
            ctx=ctx,
            policy_id=payload.policyId,
            peril=payload.peril,
            loss_date=payload.lossDate,
            emergency=payload.emergency,
        )
        return body, 201

    body, status = await IdempotencyService.run(db, ctx, idempotency_key, fp, work)
    return JSONResponse(status_code=status, content=body)


@router.get("/{session_id}")
async def get_session(
    session_id: str,
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    return await SessionService.get_session(db, ctx, session_id)


@router.post("/{session_id}/messages")
async def post_message(
    session_id: str,
    payload: AnswerRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16),
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    fp = IdempotencyService.fingerprint(
        {"op": "post_message", "sessionId": session_id, **payload.model_dump()}
    )

    async def work():
        body = await SessionService.post_message(
            db=db,
            ctx=ctx,
            session_id=session_id,
            client_turn_id=payload.clientTurnId,
            in_reply_to=payload.inReplyTo,
            text=payload.text,
            slot_id=payload.slotId,
            value=payload.value,
        )
        return body, 200

    body, status = await IdempotencyService.run(db, ctx, idempotency_key, fp, work)
    return JSONResponse(status_code=status, content=body)


@router.get("/{session_id}/stream")
async def stream_session(
    session_id: str,
    last_event_id: Optional[str] = Header(None, alias="Last-Event-ID"),
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    # Authorise BEFORE the streaming response starts so a non-owner gets a clean 404 problem.
    await SessionService.get_session(db, ctx, session_id)
    generator = SessionService.stream_events(
        db=db, ctx=ctx, session_id=session_id, last_event_id=last_event_id
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
