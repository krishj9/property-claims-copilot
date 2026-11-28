import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import ProblemException, TenantContext
from app.db.models import AuditLog, Claim, EvidenceItem, PartnerAccessRef, PartnerDelegation
from app.services.partner_registry import PartnerRegistryService


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class DelegationService:
    @staticmethod
    async def create_delegation(
        db: AsyncSession,
        ctx: TenantContext,
        claim_id: str,
        partner_id: str,
        evidence_ids: List[str],
        ttl_seconds: int = 900,
    ) -> Tuple[PartnerDelegation, List[PartnerAccessRef]]:
        """Create a claim-specific, time-bounded delegation and opaque short-lived access refs
        for accepted evidence items only."""
        if ctx.role != "adjuster":
            raise ProblemException(
                status=403,
                code="FORBIDDEN",
                title="Forbidden",
                detail="Adjuster role required to delegate claim evidence",
            )

        # Enforce explicit partner allowlist
        PartnerRegistryService.get_allowlisted_partner(partner_id, ctx.tenant_id)

        claim = (
            await db.execute(
                select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.claim_id == claim_id)
            )
        ).scalars().first()
        if not claim:
            raise ProblemException(
                status=404,
                code="CLAIM_NOT_FOUND",
                title="Claim Not Found",
                detail=f"Claim {claim_id} not found",
            )

        canonical_ids = sorted(set(evidence_ids))
        if not canonical_ids:
            raise ProblemException(
                status=422,
                code="EVIDENCE_REQUIRED",
                title="Evidence Required",
                detail="At least one accepted evidence item must be delegated",
            )

        items = list(
            (
                await db.execute(
                    select(EvidenceItem).where(
                        EvidenceItem.tenant_id == ctx.tenant_id,
                        EvidenceItem.claim_id == claim_id,
                        EvidenceItem.evidence_id.in_(canonical_ids),
                    )
                )
            ).scalars().all()
        )
        if len(items) != len(canonical_ids):
            raise ProblemException(
                status=422,
                code="EVIDENCE_NOT_FOUND",
                title="Evidence Not Found",
                detail="One or more evidence IDs do not belong to this claim",
            )
        if any(e.status != "accepted" for e in items):
            raise ProblemException(
                status=422,
                code="EVIDENCE_NOT_ACCEPTED",
                title="Evidence Not Accepted",
                detail="Only accepted evidence items may be delegated to partners",
            )

        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=ttl_seconds)
        delegation_id = f"del_{uuid.uuid4().hex[:12]}"

        delegation = PartnerDelegation(
            delegation_id=delegation_id,
            tenant_id=ctx.tenant_id,
            claim_id=claim.claim_id,
            claim_version=claim.version,
            partner_id=partner_id,
            evidence_ids=canonical_ids,
            status="active",
            expires_at=expires_at,
            created_by=ctx.actor_id,
        )
        db.add(delegation)

        refs: List[PartnerAccessRef] = []
        for item in items:
            ref_token = f"ref_{secrets.token_urlsafe(24)}"
            ref = PartnerAccessRef(
                access_ref=ref_token,
                tenant_id=ctx.tenant_id,
                delegation_id=delegation_id,
                claim_id=claim.claim_id,
                evidence_id=item.evidence_id,
                partner_id=partner_id,
                sha256=item.sha256,
                expires_at=expires_at,
            )
            db.add(ref)
            refs.append(ref)

        # Audit without logging raw access_ref tokens
        db.add(
            AuditLog(
                audit_id=f"aud_{uuid.uuid4().hex[:12]}",
                tenant_id=ctx.tenant_id,
                actor_id=ctx.actor_id,
                actor_type="adjuster",
                claim_id=claim.claim_id,
                run_id=None,
                event_type="partner.delegation_created",
                versions={
                    "delegation_id": delegation_id,
                    "partner_id": partner_id,
                    "evidence_count": len(refs),
                    "claim_version": claim.version,
                },
                decision="active",
            )
        )
        await db.commit()
        return delegation, refs

    @staticmethod
    async def redeem_access_reference(
        db: AsyncSession,
        ctx: TenantContext,
        access_ref: str,
    ) -> Dict[str, Any]:
        """Redeem an opaque accessReference strictly by the authenticated partner_id + tenant_id."""
        if ctx.role != "partner":
            raise ProblemException(
                status=403,
                code="FORBIDDEN",
                title="Forbidden",
                detail="Partner role required to redeem access reference",
            )

        ref = (
            await db.execute(
                select(PartnerAccessRef).where(
                    PartnerAccessRef.access_ref == access_ref,
                    PartnerAccessRef.tenant_id == ctx.tenant_id,
                    PartnerAccessRef.partner_id == ctx.actor_id,
                )
            )
        ).scalars().first()
        if not ref:
            raise ProblemException(
                status=404,
                code="ACCESS_REF_NOT_FOUND",
                title="Access Reference Not Found",
                detail="Access reference is invalid or not authorized for this partner/tenant",
            )

        now = datetime.now(timezone.utc)
        if _as_utc(ref.expires_at) <= now:
            raise ProblemException(
                status=410,
                code="ACCESS_REF_EXPIRED",
                title="Access Reference Expired",
                detail="This evidence access reference has expired or been revoked",
            )

        delegation = (
            await db.execute(
                select(PartnerDelegation).where(
                    PartnerDelegation.tenant_id == ctx.tenant_id,
                    PartnerDelegation.delegation_id == ref.delegation_id,
                )
            )
        ).scalars().first()
        if not delegation or delegation.status != "active" or _as_utc(delegation.expires_at) <= now:
            raise ProblemException(
                status=410,
                code="DELEGATION_INACTIVE",
                title="Delegation Inactive",
                detail="The governing partner delegation is no longer active",
            )

        evidence = (
            await db.execute(
                select(EvidenceItem).where(
                    EvidenceItem.tenant_id == ctx.tenant_id,
                    EvidenceItem.claim_id == ref.claim_id,
                    EvidenceItem.evidence_id == ref.evidence_id,
                )
            )
        ).scalars().first()
        if not evidence or evidence.sha256 != ref.sha256:
            raise ProblemException(
                status=409,
                code="EVIDENCE_INTEGRITY_MISMATCH",
                title="Evidence Integrity Mismatch",
                detail="Evidence item missing or SHA-256 checksum mismatch",
            )

        ref.redeemed_at = now
        # Log redacted tail only — never log bearer secrets or full access_ref
        db.add(
            AuditLog(
                audit_id=f"aud_{uuid.uuid4().hex[:12]}",
                tenant_id=ctx.tenant_id,
                actor_id=ctx.actor_id,
                actor_type="system",
                claim_id=ref.claim_id,
                run_id=None,
                event_type="partner.evidence_redeemed",
                versions={
                    "delegation_id": ref.delegation_id,
                    "evidence_id": ref.evidence_id,
                    "ref_tail": access_ref[-4:],
                },
                decision="redeemed",
            )
        )
        await db.commit()

        return {
            "delegationId": ref.delegation_id,
            "claimId": ref.claim_id,
            "evidenceId": evidence.evidence_id,
            "mediaType": evidence.media_type,
            "fileName": evidence.file_name,
            "sha256": evidence.sha256,
            "expiresAt": _as_utc(ref.expires_at).isoformat(),
        }

    @staticmethod
    async def revoke_delegation(db: AsyncSession, tenant_id: str, delegation_id: str) -> None:
        now = datetime.now(timezone.utc)
        delegation = (
            await db.execute(
                select(PartnerDelegation).where(
                    PartnerDelegation.tenant_id == tenant_id,
                    PartnerDelegation.delegation_id == delegation_id,
                )
            )
        ).scalars().first()
        if delegation:
            delegation.status = "cancelled"
        refs = list(
            (
                await db.execute(
                    select(PartnerAccessRef).where(
                        PartnerAccessRef.tenant_id == tenant_id,
                        PartnerAccessRef.delegation_id == delegation_id,
                    )
                )
            ).scalars().all()
        )
        for r in refs:
            r.expires_at = now - timedelta(seconds=1)
        await db.commit()
