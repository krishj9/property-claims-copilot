import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import ProblemException, TenantContext
from app.db.models import AuditLog, Claim, ClaimResolution, EvidenceItem, IntakeSession, OutboxEvent
from app.services.constants import REQUIRED_EVIDENCE_SLOTS
from app.services.idempotency_service import IdempotencyService


def _unprocessable(code: str, title: str, detail: str) -> ProblemException:
    return ProblemException(status=422, code=code, title=title, detail=detail)


class ClaimService:
    @staticmethod
    def _claim_body(claim: Claim) -> Dict[str, Any]:
        return {
            "claimId": claim.claim_id,
            "sessionId": claim.session_id,
            "claimReference": claim.claim_reference,
            "status": claim.status,
            "version": claim.version,
            "createdAt": claim.created_at.isoformat(),
        }

    @staticmethod
    async def load_claim(db: AsyncSession, ctx: TenantContext, claim_id: str) -> Claim:
        """Tenant- and owner-scoped claim lookup (adjusters see their tenant's claims)."""
        query = select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.claim_id == claim_id)
        if ctx.role != "adjuster":
            query = query.where(Claim.actor_id == ctx.actor_id)
        claim = (await db.execute(query)).scalars().first()
        if claim is None:
            raise ProblemException(
                status=404,
                code="CLAIM_NOT_FOUND",
                title="Claim Not Found",
                detail=f"Claim {claim_id} not found",
            )
        return claim

    # ------------------------------------------------------------------ submit
    @staticmethod
    async def submit_claim(
        db: AsyncSession,
        ctx: TenantContext,
        idempotency_key: str,
        session_id: str,
        confirmed_revision: int,
        attested: bool,
        evidence_ids: List[str],
    ) -> Tuple[Dict[str, Any], int]:
        canonical_ids = sorted(set(evidence_ids))
        fp = IdempotencyService.fingerprint(
            {
                "op": "submit_claim",
                "sessionId": session_id,
                "confirmedRevision": confirmed_revision,
                "attested": attested,
                "evidenceIds": canonical_ids,
            }
        )

        async def work() -> Tuple[Dict[str, Any], int]:
            return await ClaimService._submit_work(
                db, ctx, session_id, confirmed_revision, attested, canonical_ids
            )

        # A concurrent submit with a *different* key for the same session loses the
        # UNIQUE(tenant_id, session_id) race; retry once so it resolves to the existing
        # claim (200 when equivalent) or a clean 409 instead of a 500.
        for attempt in range(2):
            try:
                return await IdempotencyService.run(
                    db, ctx, idempotency_key, fp, work, replay_status=200
                )
            except IntegrityError:
                await db.rollback()
                if attempt == 1:
                    raise
        raise RuntimeError("unreachable")

    @staticmethod
    async def _submit_work(
        db: AsyncSession,
        ctx: TenantContext,
        session_id: str,
        confirmed_revision: int,
        attested: bool,
        evidence_ids: List[str],
    ) -> Tuple[Dict[str, Any], int]:
        """Everything below happens in ONE transaction committed by IdempotencyService.run
        together with the completed idempotency record (flush only, never commit here)."""
        # Permanent per-session uniqueness; an equivalent duplicate resolves to the claim.
        existing = (
            await db.execute(
                select(Claim).where(
                    Claim.tenant_id == ctx.tenant_id, Claim.session_id == session_id
                )
            )
        ).scalars().first()
        if existing is not None:
            snapshot = existing.snapshot or {}
            equivalent = (
                existing.actor_id == ctx.actor_id
                and existing.attested_revision == confirmed_revision
                and sorted(snapshot.get("evidenceIds", [])) == evidence_ids
            )
            if equivalent:
                return ClaimService._claim_body(existing), 200
            raise ProblemException(
                status=409,
                code="CLAIM_ALREADY_EXISTS",
                title="Claim Already Exists",
                detail="A different claim was already submitted for this session",
            )

        session = (
            await db.execute(
                select(IntakeSession).where(
                    IntakeSession.tenant_id == ctx.tenant_id,
                    IntakeSession.session_id == session_id,
                )
            )
        ).scalars().first()
        if session is None or session.actor_id != ctx.actor_id:
            raise ProblemException(
                status=404,
                code="SESSION_NOT_FOUND",
                title="Session Not Found",
                detail="Intake session not found",
            )
        if not attested:
            raise _unprocessable(
                "ATTESTATION_REQUIRED", "Attestation Required", "Attestation is required"
            )
        if session.state != "ready":
            raise ProblemException(
                status=409,
                code="SESSION_NOT_READY",
                title="Session Not Ready",
                detail="The intake summary has not been generated or the session is closed",
            )
        if confirmed_revision != session.revision:
            raise ProblemException(
                status=409,
                code="STALE_REVISION",
                title="Stale Revision",
                detail=f"Confirmed revision {confirmed_revision} != current {session.revision}",
            )

        # Evidence manifest validation: every ID must belong to this tenant+session and be
        # accepted, and every required slot must be covered.
        if not evidence_ids:
            raise _unprocessable(
                "REQUIRED_EVIDENCE_MISSING",
                "Required Evidence Missing",
                "Required evidence must be listed and accepted",
            )
        items = list(
            (
                await db.execute(
                    select(EvidenceItem).where(
                        EvidenceItem.tenant_id == ctx.tenant_id,
                        EvidenceItem.session_id == session_id,
                        EvidenceItem.claim_id.is_(None),
                        EvidenceItem.evidence_id.in_(evidence_ids),
                    )
                )
            ).scalars().all()
        )
        found = {e.evidence_id for e in items}
        if set(evidence_ids) - found:
            raise _unprocessable(
                "EVIDENCE_NOT_FOUND",
                "Evidence Not Found",
                "One or more evidence IDs do not belong to this session",
            )
        if any(e.status != "accepted" for e in items):
            raise _unprocessable(
                "EVIDENCE_NOT_ACCEPTED",
                "Evidence Not Accepted",
                "All listed evidence must be accepted; remove or replace rejected files",
            )
        covered = {e.slot_id for e in items}
        if any(slot not in covered for slot in REQUIRED_EVIDENCE_SLOTS):
            raise _unprocessable(
                "REQUIRED_EVIDENCE_MISSING",
                "Required Evidence Missing",
                "A required evidence slot has no accepted file",
            )

        claim_id = f"clm_{uuid.uuid4().hex[:12]}"
        claim_ref = f"CLM-2026-{uuid.uuid4().hex[:6].upper()}"
        snapshot_data = {
            "policyId": session.policy_id,
            "slots": session.slots,
            "evidenceIds": evidence_ids,
            "attestedRevision": confirmed_revision,
        }
        claim = Claim(
            claim_id=claim_id,
            tenant_id=ctx.tenant_id,
            actor_id=ctx.actor_id,
            session_id=session_id,
            claim_reference=claim_ref,
            status="adjuster_review",
            version=1,
            attested_revision=confirmed_revision,
            snapshot=snapshot_data,
            created_at=datetime.now(timezone.utc),
        )
        db.add(claim)
        session.state = "submitted"
        for e in items:
            e.claim_id = claim_id
            e.expires_at = None

        db.add(
            OutboxEvent(
                event_id=f"evt_{uuid.uuid4().hex[:12]}",
                tenant_id=ctx.tenant_id,
                aggregate_id=claim_id,
                event_type="claim.submitted",
                payload={"claimId": claim_id, "claimReference": claim_ref},
            )
        )
        db.add(
            AuditLog(
                audit_id=f"aud_{uuid.uuid4().hex[:12]}",
                tenant_id=ctx.tenant_id,
                actor_id=ctx.actor_id,
                actor_type="user",
                claim_id=claim_id,
                run_id=None,
                event_type="claim.submitted",
                versions={"claim_version": 1, "attested_revision": confirmed_revision},
                decision="submitted",
            )
        )
        await db.flush()  # surfaces UNIQUE(tenant_id, session_id) violations here
        return ClaimService._claim_body(claim), 201

    # ------------------------------------------------------------------- reads
    @staticmethod
    async def list_claims(
        db: AsyncSession,
        ctx: TenantContext,
        cursor: Optional[str] = None,
        limit: int = 20,
        session_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        query = select(Claim).where(Claim.tenant_id == ctx.tenant_id)
        if ctx.role != "adjuster":
            query = query.where(Claim.actor_id == ctx.actor_id)
        if session_id:
            query = query.where(Claim.session_id == session_id)
        query = query.order_by(Claim.created_at.desc()).limit(limit)
        claims = list((await db.execute(query)).scalars().all())
        return {"items": [ClaimService._claim_body(c) for c in claims], "nextCursor": None}

    @staticmethod
    async def list_requests(
        db: AsyncSession, ctx: TenantContext, claim_id: str
    ) -> List[Dict[str, Any]]:
        await ClaimService.load_claim(db, ctx, claim_id)  # ownership check
        return []

    @staticmethod
    async def get_claim(db: AsyncSession, ctx: TenantContext, claim_id: str) -> Dict[str, Any]:
        claim = await ClaimService.load_claim(db, ctx, claim_id)
        evidence_items = list(
            (
                await db.execute(
                    select(EvidenceItem).where(
                        EvidenceItem.tenant_id == ctx.tenant_id,
                        EvidenceItem.claim_id == claim_id,
                    )
                )
            ).scalars().all()
        )
        evidence_list = [
            {
                "evidenceId": e.evidence_id,
                "status": e.status,
                "sha256": e.sha256,
                "mediaType": e.media_type,
                "fileName": e.file_name,
            }
            for e in evidence_items
        ]
        timeline = [
            {
                "eventId": f"tl_{claim.claim_id}_submitted",
                "title": "Claim Submitted",
                "occurredAt": claim.created_at.isoformat(),
            }
        ]
        if claim.status == "resolved":
            resolution = (
                await db.execute(
                    select(ClaimResolution).where(
                        ClaimResolution.tenant_id == ctx.tenant_id,
                        ClaimResolution.claim_id == claim_id,
                    )
                )
            ).scalars().first()
            resolved_at = (
                resolution.created_at.isoformat()
                if resolution and resolution.created_at
                else claim.created_at.isoformat()
            )
            timeline.append(
                {
                    "eventId": f"tl_{claim.claim_id}_resolved",
                    "title": "Adjuster Review Completed",
                    "occurredAt": resolved_at,
                }
            )
        elif claim.status == "adjuster_review":
            timeline.append(
                {
                    "eventId": f"tl_{claim.claim_id}_review",
                    "title": "Under Adjuster Review",
                    "occurredAt": claim.created_at.isoformat(),
                }
            )
        return {
            "claim": ClaimService._claim_body(claim),
            "timeline": timeline,
            "evidence": evidence_list,
        }
