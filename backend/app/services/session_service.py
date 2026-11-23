import uuid
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any, AsyncGenerator
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import EvidenceItem, IntakeSession, SessionMessage, Policy
from app.services.constants import REQUIRED_EVIDENCE_SLOTS
from app.auth import TenantContext, ProblemException

class SessionService:
    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    async def create_session(
        db: AsyncSession,
        ctx: TenantContext,
        policy_id: str,
        peril: Optional[str] = None,
        loss_date: Optional[str] = None,
        emergency: Optional[bool] = False,
    ) -> Dict[str, Any]:
        # Validate policy belongs to tenant
        p_res = await db.execute(
            select(Policy).where(
                Policy.tenant_id == ctx.tenant_id,
                Policy.policy_id == policy_id,
            )
        )
        if not p_res.scalars().first():
            raise ProblemException(
                status=404,
                code="POLICY_NOT_FOUND",
                title="Policy Not Found",
                detail=f"Policy {policy_id} is not accessible under this account",
            )

        session_id = f"ses_{uuid.uuid4().hex[:12]}"
        initial_slots = {}
        if peril:
            initial_slots["peril"] = peril
        if loss_date:
            initial_slots["loss_date"] = loss_date
        if emergency:
            initial_slots["emergency"] = emergency

        session = IntakeSession(
            session_id=session_id,
            tenant_id=ctx.tenant_id,
            actor_id=ctx.actor_id,
            policy_id=policy_id,
            revision=1,
            state="intake",
            slots=initial_slots,
        )
        db.add(session)

        # Emit initial envelopes
        # 1. Text greeting
        msg1_id = f"msg_{uuid.uuid4().hex[:12]}"
        msg1_payload = {
            "kind": "text",
            "messageId": msg1_id,
            "createdAt": SessionService._now_iso(),
            "text": "Hello, I am your Claims Assistant. Let's gather the necessary details for your property claim.",
        }
        db.add(
            SessionMessage(
                session_id=session_id,
                tenant_id=ctx.tenant_id,
                message_id=msg1_id,
                client_turn_id=None,
                kind="text",
                payload=msg1_payload,
            )
        )

        # 2. Evidence request for mandatory damage photo
        msg2_id = f"msg_{uuid.uuid4().hex[:12]}"
        msg2_payload = {
            "kind": "evidence_request",
            "messageId": msg2_id,
            "createdAt": SessionService._now_iso(),
            "slots": [
                {
                    "slotId": "damage_photo",
                    "label": "Photo of primary property damage",
                    "required": True,
                }
            ],
        }
        db.add(
            SessionMessage(
                session_id=session_id,
                tenant_id=ctx.tenant_id,
                message_id=msg2_id,
                client_turn_id=None,
                kind="evidence_request",
                payload=msg2_payload,
            )
        )

        await db.flush()  # committed with the idempotency record by IdempotencyService.run
        return await SessionService.get_session(db, ctx, session_id)

    @staticmethod
    async def get_session(
        db: AsyncSession,
        ctx: TenantContext,
        session_id: str,
    ) -> Dict[str, Any]:
        s_res = await db.execute(
            select(IntakeSession).where(
                IntakeSession.tenant_id == ctx.tenant_id,
                IntakeSession.session_id == session_id,
            )
        )
        session = s_res.scalars().first()
        if not session:
            raise ProblemException(
                status=404,
                code="SESSION_NOT_FOUND",
                title="Session Not Found",
                detail=f"Session {session_id} not found",
            )
        # Ensure actor ownership
        if session.actor_id != ctx.actor_id and ctx.role != "adjuster":
            raise ProblemException(
                status=404,
                code="SESSION_NOT_FOUND",
                title="Session Not Found",
                detail=f"Session {session_id} not found",
            )

        # Fetch messages in order
        m_res = await db.execute(
            select(SessionMessage)
            .where(
                SessionMessage.tenant_id == ctx.tenant_id,
                SessionMessage.session_id == session_id,
            )
            .order_by(SessionMessage.id.asc())
        )
        messages = list(m_res.scalars().all())

        message_list = [m.payload for m in messages]

        # requiredEvidenceIds = IDs of accepted evidence covering the required slots.
        ev_res = await db.execute(
            select(EvidenceItem)
            .where(
                EvidenceItem.tenant_id == ctx.tenant_id,
                EvidenceItem.session_id == session_id,
                EvidenceItem.status == "accepted",
                EvidenceItem.slot_id.in_(REQUIRED_EVIDENCE_SLOTS),
            )
            .order_by(EvidenceItem.created_at.asc(), EvidenceItem.evidence_id.asc())
        )
        required_ids = [e.evidence_id for e in ev_res.scalars().all()]
        last_event_id = str(messages[-1].id) if messages else "0"

        return {
            "sessionId": session.session_id,
            "policyId": session.policy_id,
            "revision": session.revision,
            "state": session.state,
            "messages": message_list,
            "lastEventId": last_event_id,
            "requiredEvidenceIds": required_ids,
        }

    @staticmethod
    async def post_message(
        db: AsyncSession,
        ctx: TenantContext,
        session_id: str,
        client_turn_id: str,
        in_reply_to: str,
        text: Optional[str] = None,
        slot_id: Optional[str] = None,
        value: Optional[Any] = None,
    ) -> Dict[str, Any]:
        s_res = await db.execute(
            select(IntakeSession).where(
                IntakeSession.tenant_id == ctx.tenant_id,
                IntakeSession.session_id == session_id,
            )
        )
        session = s_res.scalars().first()
        if not session:
            raise ProblemException(
                status=404,
                code="SESSION_NOT_FOUND",
                title="Session Not Found",
                detail="Session not found",
            )
        if session.actor_id != ctx.actor_id:
            raise ProblemException(
                status=404,
                code="SESSION_NOT_FOUND",
                title="Session Not Found",
                detail="Session not found",
            )
        if session.state == "submitted":
            raise ProblemException(
                status=409,
                code="SESSION_SUBMITTED",
                title="Session Already Submitted",
                detail="Cannot post messages to a submitted session",
            )

        # Check turn deduplication
        existing_turn = await db.execute(
            select(SessionMessage).where(
                SessionMessage.session_id == session_id,
                SessionMessage.client_turn_id == client_turn_id,
            )
        )
        if existing_turn.scalars().first():
            # Return current session without re-processing turn
            return await SessionService.get_session(db, ctx, session_id)

        # Record user message
        user_msg_id = f"msg_usr_{uuid.uuid4().hex[:12]}"
        user_payload = {
            "kind": "user",
            "messageId": user_msg_id,
            "clientTurnId": client_turn_id,
            "text": text or str(value or ""),
            "createdAt": SessionService._now_iso(),
        }
        db.add(
            SessionMessage(
                session_id=session_id,
                tenant_id=ctx.tenant_id,
                message_id=user_msg_id,
                client_turn_id=client_turn_id,
                kind="user",
                payload=user_payload,
            )
        )

        # Advance slots
        updated_slots = dict(session.slots)
        if slot_id:
            updated_slots[slot_id] = value if value is not None else text
        elif text:
            updated_slots["incident_description"] = text
        session.slots = updated_slots

        # Mock agent envelope progression
        # Emit summary_card and mark session ready
        session.revision += 1
        summary_msg_id = f"msg_{uuid.uuid4().hex[:12]}"
        summary_payload = {
            "kind": "summary_card",
            "messageId": summary_msg_id,
            "createdAt": SessionService._now_iso(),
            "revision": session.revision,
            "slots": session.slots,
            "attestationText": "I certify that the information provided in this claim report is true and accurate to the best of my knowledge.",
        }
        db.add(
            SessionMessage(
                session_id=session_id,
                tenant_id=ctx.tenant_id,
                message_id=summary_msg_id,
                client_turn_id=None,
                kind="summary_card",
                payload=summary_payload,
            )
        )
        session.state = "ready"

        await db.flush()  # committed with the idempotency record by IdempotencyService.run
        return await SessionService.get_session(db, ctx, session_id)

    @staticmethod
    async def stream_events(
        db: AsyncSession,
        ctx: TenantContext,
        session_id: str,
        last_event_id: Optional[str] = None,
    ) -> AsyncGenerator[str, None]:
        # Validate session ownership
        s_res = await db.execute(
            select(IntakeSession).where(
                IntakeSession.tenant_id == ctx.tenant_id,
                IntakeSession.session_id == session_id,
            )
        )
        session = s_res.scalars().first()
        if not session or (session.actor_id != ctx.actor_id and ctx.role != "adjuster"):
            raise ProblemException(
                status=404,
                code="SESSION_NOT_FOUND",
                title="Session Not Found",
            )

        query = select(SessionMessage).where(
            SessionMessage.tenant_id == ctx.tenant_id,
            SessionMessage.session_id == session_id,
        )
        if last_event_id and last_event_id.isdigit():
            query = query.where(SessionMessage.id > int(last_event_id))

        query = query.order_by(SessionMessage.id.asc())
        res = await db.execute(query)
        messages = list(res.scalars().all())

        import json
        for msg in messages:
            data = json.dumps(msg.payload)
            yield f"id: {msg.id}\nevent: message.created\ndata: {data}\n\n"
