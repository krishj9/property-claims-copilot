import hashlib
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import ProblemException, TenantContext
from app.config import get_settings
from app.db.models import AuditLog, Claim, EvidenceItem, IntakeSession
from app.services.constants import EVIDENCE_TTL_DAYS

settings = get_settings()

# File-signature (magic byte) detection: the client Content-Type is never trusted.
SIGNATURES = [
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"%PDF-", "application/pdf"),
]
# Mock scanner marker (industry-standard harmless test string).
EICAR = b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE"


def detect_media_type(content: bytes) -> Optional[str]:
    for prefix, media_type in SIGNATURES:
        if content.startswith(prefix):
            return media_type
    return None


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _view(item: EvidenceItem) -> Dict[str, Any]:
    return {
        "evidenceId": item.evidence_id,
        "status": item.status,
        "sha256": item.sha256,
        "mediaType": item.media_type,
        "fileName": item.file_name,
    }


def _not_found(detail: str = "Evidence not found") -> ProblemException:
    return ProblemException(
        status=404, code="EVIDENCE_NOT_FOUND", title="Evidence Not Found", detail=detail
    )


class EvidenceService:
    # ------------------------------------------------------------------ helpers
    @staticmethod
    async def _owned_session(
        db: AsyncSession, ctx: TenantContext, session_id: str, allow_adjuster: bool
    ) -> IntakeSession:
        res = await db.execute(
            select(IntakeSession).where(
                IntakeSession.tenant_id == ctx.tenant_id,
                IntakeSession.session_id == session_id,
            )
        )
        session = res.scalars().first()
        owner_ok = session is not None and (
            session.actor_id == ctx.actor_id or (allow_adjuster and ctx.role == "adjuster")
        )
        if not owner_ok:
            # 404 (not 403) so the existence of another user's session is not disclosed.
            raise ProblemException(
                status=404,
                code="SESSION_NOT_FOUND",
                title="Session Not Found",
                detail="Intake session not found",
            )
        return session

    @staticmethod
    async def _owned_claim(
        db: AsyncSession, ctx: TenantContext, claim_id: str, allow_adjuster: bool
    ) -> Claim:
        res = await db.execute(
            select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.claim_id == claim_id)
        )
        claim = res.scalars().first()
        owner_ok = claim is not None and (
            claim.actor_id == ctx.actor_id or (allow_adjuster and ctx.role == "adjuster")
        )
        if not owner_ok:
            raise ProblemException(
                status=404, code="CLAIM_NOT_FOUND", title="Claim Not Found", detail="Claim not found"
            )
        return claim

    @staticmethod
    async def _ingest(
        db: AsyncSession,
        ctx: TenantContext,
        *,
        session_id: str,
        claim_id: Optional[str],
        slot_id: str,
        declared_sha256: str,
        content: bytes,
        filename: Optional[str],
        declared_type: Optional[str],
    ) -> Dict[str, Any]:
        """Quarantine -> validate (size / signature / checksum) -> scan -> accept or reject.

        Does not commit; the caller's idempotency transaction commits.
        """
        # Attachment cap: rejected files do not count.
        cnt = await db.execute(
            select(func.count(EvidenceItem.evidence_id)).where(
                EvidenceItem.tenant_id == ctx.tenant_id,
                EvidenceItem.session_id == session_id,
                EvidenceItem.status != "rejected",
            )
        )
        if (cnt.scalar() or 0) >= settings.max_attachments_per_session:
            raise ProblemException(
                status=422,
                code="MAX_ATTACHMENTS_EXCEEDED",
                title="Attachment Limit Exceeded",
                detail=f"Maximum of {settings.max_attachments_per_session} attachments per session",
            )

        if len(content) == 0:
            raise ProblemException(
                status=422, code="EMPTY_FILE", title="Empty File", detail="File is empty"
            )
        if len(content) > settings.max_file_size_bytes:
            raise ProblemException(
                status=413,
                code="FILE_TOO_LARGE",
                title="File Too Large",
                detail="File exceeds the 10 MiB limit",
            )

        detected = detect_media_type(content)
        if detected is None or detected not in settings.allowed_media_types:
            raise ProblemException(
                status=415,
                code="UNSUPPORTED_MEDIA_TYPE",
                title="Unsupported Media Type",
                detail="Only JPEG, PNG and PDF files are accepted",
            )
        if declared_type != detected:
            raise ProblemException(
                status=415,
                code="MEDIA_TYPE_MISMATCH",
                title="Media Type Mismatch",
                detail="Declared content type does not match the file signature",
            )

        safe_name = (Path(filename or "upload").name or "upload")[:200]
        evidence_id = f"evi_{uuid.uuid4().hex[:12]}"
        root = Path(settings.evidence_storage_dir)
        quarantine_path = root / "quarantine" / ctx.tenant_id / session_id / f"{evidence_id}_{safe_name}"
        quarantine_path.parent.mkdir(parents=True, exist_ok=True)
        quarantine_path.write_bytes(content)

        item = EvidenceItem(
            evidence_id=evidence_id,
            tenant_id=ctx.tenant_id,
            session_id=session_id,
            claim_id=claim_id,
            slot_id=slot_id,
            status="received",
            sha256=hashlib.sha256(content).hexdigest(),
            media_type=detected,
            file_name=safe_name,
            object_key=str(quarantine_path),
            expires_at=None
            if claim_id
            else datetime.now(timezone.utc) + timedelta(days=EVIDENCE_TTL_DAYS),
        )
        db.add(item)
        await db.flush()

        item.status = "scanning"
        await db.flush()

        reason: Optional[str] = None
        if item.sha256 != declared_sha256.lower():
            reason = "SHA-256 checksum mismatch"
        elif EICAR in content:
            reason = "Malware signature detected"

        if reason:
            item.status = "rejected"
            item.rejection_reason = reason
            quarantine_path.unlink(missing_ok=True)
        else:
            accepted_path = root / "accepted" / ctx.tenant_id / session_id / quarantine_path.name
            accepted_path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(quarantine_path, accepted_path)
            item.object_key = str(accepted_path)
            item.status = "accepted"
        await db.flush()
        return _view(item)

    # ------------------------------------------------------------- session API
    @staticmethod
    async def upload_session_evidence(
        db: AsyncSession,
        ctx: TenantContext,
        session_id: str,
        content: bytes,
        filename: Optional[str],
        content_type: Optional[str],
        slot_id: str,
        sha256: str,
    ) -> Dict[str, Any]:
        session = await EvidenceService._owned_session(db, ctx, session_id, allow_adjuster=False)
        if session.state in ("submitted", "expired"):
            raise ProblemException(
                status=409,
                code="SESSION_CLOSED",
                title="Session Closed",
                detail="Evidence cannot be attached to a submitted or expired session",
            )
        return await EvidenceService._ingest(
            db,
            ctx,
            session_id=session_id,
            claim_id=None,
            slot_id=slot_id,
            declared_sha256=sha256,
            content=content,
            filename=filename,
            declared_type=content_type,
        )

    @staticmethod
    async def get_session_evidence(
        db: AsyncSession, ctx: TenantContext, session_id: str, evidence_id: str
    ) -> Dict[str, Any]:
        await EvidenceService._owned_session(db, ctx, session_id, allow_adjuster=True)
        res = await db.execute(
            select(EvidenceItem).where(
                EvidenceItem.tenant_id == ctx.tenant_id,
                EvidenceItem.session_id == session_id,
                EvidenceItem.evidence_id == evidence_id,
            )
        )
        item = res.scalars().first()
        if item is None:
            raise _not_found()
        expires = _aware(item.expires_at)
        if item.claim_id is None and expires is not None and expires < datetime.now(timezone.utc):
            raise _not_found()
        return _view(item)

    # --------------------------------------------------------------- claim API
    @staticmethod
    async def upload_claim_evidence(
        db: AsyncSession,
        ctx: TenantContext,
        claim_id: str,
        content: bytes,
        filename: Optional[str],
        content_type: Optional[str],
        slot_id: str,
        sha256: str,
    ) -> Dict[str, Any]:
        claim = await EvidenceService._owned_claim(db, ctx, claim_id, allow_adjuster=False)
        view = await EvidenceService._ingest(
            db,
            ctx,
            session_id=claim.session_id,
            claim_id=claim_id,
            slot_id=slot_id,
            declared_sha256=sha256,
            content=content,
            filename=filename,
            declared_type=content_type,
        )
        # Material new accepted evidence bumps claim.version and invalidates stale approval (§6)
        if view["status"] == "accepted":
            prev_version = claim.version
            was_resolved = claim.status == "resolved"
            claim.version = prev_version + 1
            if was_resolved:
                claim.status = "adjuster_review"
            db.add(
                AuditLog(
                    audit_id=f"aud_{uuid.uuid4().hex[:12]}",
                    tenant_id=ctx.tenant_id,
                    actor_id=ctx.actor_id,
                    actor_type="user",
                    claim_id=claim.claim_id,
                    run_id=None,
                    event_type=(
                        "claim.approval_invalidated_new_evidence"
                        if was_resolved
                        else "claim.evidence_appended"
                    ),
                    versions={
                        "previous_version": prev_version,
                        "claim_version": claim.version,
                        "evidence_id": view["evidenceId"],
                    },
                    decision="adjuster_review" if was_resolved else claim.status,
                    override_reason=(
                        "Material new evidence invalidated stale human approval; re-review required."
                        if was_resolved
                        else None
                    ),
                )
            )
            await db.flush()
        return view

    @staticmethod
    async def get_claim_evidence(
        db: AsyncSession, ctx: TenantContext, claim_id: str, evidence_id: str
    ) -> Dict[str, Any]:
        await EvidenceService._owned_claim(db, ctx, claim_id, allow_adjuster=True)
        res = await db.execute(
            select(EvidenceItem).where(
                EvidenceItem.tenant_id == ctx.tenant_id,
                EvidenceItem.claim_id == claim_id,
                EvidenceItem.evidence_id == evidence_id,
            )
        )
        item = res.scalars().first()
        if item is None:
            raise _not_found()
        return _view(item)

    # --------------------------------------------------------------- retention
    @staticmethod
    async def purge_expired_evidence(db: AsyncSession, now: Optional[datetime] = None) -> int:
        """Delete unsubmitted evidence past its 7-day expiry (all tenants; background job)."""
        now = now or datetime.now(timezone.utc)
        res = await db.execute(
            select(EvidenceItem).where(
                EvidenceItem.claim_id.is_(None), EvidenceItem.expires_at.is_not(None)
            )
        )
        purged = 0
        for item in res.scalars().all():
            if _aware(item.expires_at) < now:
                Path(item.object_key).unlink(missing_ok=True)
                await db.delete(item)
                purged += 1
        await db.commit()
        return purged
