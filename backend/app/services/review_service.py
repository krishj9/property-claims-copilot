import uuid
from typing import Any, Dict, List

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import ProblemException, TenantContext
from app.db.models import AuditLog, Claim, ClaimResolution
from app.services.constants import CLAIM_OUTCOMES


def _conflict(code: str, title: str, detail: str) -> ProblemException:
    return ProblemException(status=409, code=code, title=title, detail=detail)


class ReviewService:
    @staticmethod
    async def approve_claim(
        db: AsyncSession,
        ctx: TenantContext,
        claim_id: str,
        claim_version: int,
        outcome: str,
        summary: str,
        cited_clauses: List[Dict[str, str]],
        next_steps: List[str],
    ) -> Dict[str, Any]:
        if ctx.role != "adjuster":
            raise ProblemException(
                status=403,
                code="FORBIDDEN",
                title="Forbidden",
                detail="Adjuster role required for claim approval",
            )
        if outcome not in CLAIM_OUTCOMES:
            raise ProblemException(
                status=422, code="INVALID_OUTCOME", title="Invalid Outcome", detail="Unknown outcome"
            )
        if len(cited_clauses) > 2:
            raise ProblemException(
                status=422,
                code="TOO_MANY_CITED_CLAUSES",
                title="Too Many Cited Clauses",
                detail="A maximum of 2 highlighted clauses are allowed",
            )

        claim = (
            await db.execute(
                select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.claim_id == claim_id)
            )
        ).scalars().first()
        if claim is None:
            raise ProblemException(
                status=404, code="CLAIM_NOT_FOUND", title="Claim Not Found", detail="Claim not found"
            )
        if claim.status == "resolved":
            raise _conflict(
                "CLAIM_ALREADY_RESOLVED", "Claim Already Resolved", "This claim already has an approved outcome"
            )
        if claim.status != "adjuster_review":
            raise _conflict(
                "CLAIM_NOT_REVIEWABLE", "Claim Not Reviewable", "Claim is not awaiting adjuster review"
            )
        # Approval is bound to the exact revision the adjuster reviewed.
        if claim.version != claim_version:
            raise _conflict(
                "VERSION_CONFLICT",
                "Version Conflict",
                f"Approval version {claim_version} does not match current claim version {claim.version}",
            )

        # Compare-and-set so two concurrent approvals cannot both win.
        res = await db.execute(
            update(Claim)
            .where(
                Claim.tenant_id == ctx.tenant_id,
                Claim.claim_id == claim_id,
                Claim.version == claim_version,
                Claim.status == "adjuster_review",
            )
            .values(status="resolved")
        )
        if res.rowcount != 1:
            await db.rollback()
            raise _conflict(
                "CLAIM_ALREADY_RESOLVED", "Claim Already Resolved", "Claim changed during approval"
            )

        db.add(
            ClaimResolution(
                claim_id=claim_id,
                tenant_id=ctx.tenant_id,
                outcome=outcome,
                summary=summary,
                cited_clauses=cited_clauses,
                next_steps=next_steps,
                approved_by=ctx.actor_id,
                claim_version=claim_version,
            )
        )
        db.add(
            AuditLog(
                audit_id=f"aud_{uuid.uuid4().hex[:12]}",
                tenant_id=ctx.tenant_id,
                actor_id=ctx.actor_id,
                actor_type="adjuster",
                claim_id=claim_id,
                run_id=None,
                event_type="claim.approved",
                versions={"claim_version": claim_version},
                decision=outcome,
            )
        )
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise _conflict(
                "CLAIM_ALREADY_RESOLVED", "Claim Already Resolved", "Claim already approved"
            )
        return {
            "claimId": claim_id,
            "status": "resolved",
            "version": claim_version,
            "outcome": outcome,
        }

    @staticmethod
    async def get_outcome(db: AsyncSession, ctx: TenantContext, claim_id: str) -> Dict[str, Any]:
        query = select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.claim_id == claim_id)
        if ctx.role != "adjuster":
            query = query.where(Claim.actor_id == ctx.actor_id)
        claim = (await db.execute(query)).scalars().first()
        if claim is None:
            raise ProblemException(
                status=404, code="CLAIM_NOT_FOUND", title="Claim Not Found", detail="Claim not found"
            )

        resolution = (
            await db.execute(
                select(ClaimResolution).where(
                    ClaimResolution.tenant_id == ctx.tenant_id,
                    ClaimResolution.claim_id == claim_id,
                )
            )
        ).scalars().first()

        # Human authority: no outcome without an approval for the CURRENT claim revision.
        if resolution is None or claim.status != "resolved" or resolution.claim_version != claim.version:
            raise _conflict(
                "CLAIM_NOT_RESOLVED",
                "Claim Not Resolved",
                "This claim is awaiting adjuster review. An outcome is available once a human approves it.",
            )
        return {
            "claimId": resolution.claim_id,
            "outcome": resolution.outcome,
            "summary": resolution.summary,
            "citedClauses": resolution.cited_clauses,
            "nextSteps": resolution.next_steps,
        }
