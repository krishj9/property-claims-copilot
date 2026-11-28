import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.a2a.client import A2AClient
from app.a2a.schemas import (
    DelegatedEvidenceRef,
    InspectionReportPayload,
    InspectionRequestPayload,
)
from app.auth import ProblemException, TenantContext
from app.db.models import AuditLog, Claim, InspectionReport, InspectionRequest, PartnerDelegation
from app.services.delegation_service import DelegationService
from app.services.partner_registry import PartnerRegistryService

UNTRUSTED_PARTNER_START = "<<<UNTRUSTED_PARTNER_REPORT>>>"
UNTRUSTED_PARTNER_END = "<<<END_UNTRUSTED_PARTNER_REPORT>>>"


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def delimit_partner_text(text: str) -> str:
    """Wrap untrusted partner observation text in explicit delimiters per Rule 02 & §11."""
    return f"{UNTRUSTED_PARTNER_START}\n{text}\n{UNTRUSTED_PARTNER_END}"


class InspectionService:
    @staticmethod
    async def request_inspection(
        db: AsyncSession,
        ctx: TenantContext,
        claim_id: str,
        partner_id: str,
        instructions: str,
        evidence_ids: List[str],
        a2a_client: A2AClient,
        run_id: Optional[str] = None,
        simulation_mode: Optional[str] = None,
        timeout_seconds: int = 120,
    ) -> Dict[str, Any]:
        """Delegate accepted claim evidence and dispatch an A2A inspect_property_evidence task."""
        if ctx.role != "adjuster":
            raise ProblemException(
                status=403, code="FORBIDDEN", title="Forbidden", detail="Adjuster role required"
            )

        PartnerRegistryService.get_allowlisted_partner(partner_id, ctx.tenant_id)

        claim = (
            await db.execute(
                select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.claim_id == claim_id)
            )
        ).scalars().first()
        if not claim:
            raise ProblemException(
                status=404, code="CLAIM_NOT_FOUND", title="Claim Not Found", detail="Claim not found"
            )

        # 1. Create scoped delegation + opaque short-lived access references
        delegation, refs = await DelegationService.create_delegation(
            db=db,
            ctx=ctx,
            claim_id=claim_id,
            partner_id=partner_id,
            evidence_ids=evidence_ids,
            ttl_seconds=max(timeout_seconds * 2, 300),
        )

        # 2. Build strict requestSchema payload (no credentials embedded)
        req_payload = InspectionRequestPayload(
            delegationId=delegation.delegation_id,
            schemaVersion="2.2.0",
            claimReference=claim.claim_reference,
            claimRevision=str(claim.version),
            instructions=instructions,
            evidence=[
                DelegatedEvidenceRef(
                    evidenceId=r.evidence_id,
                    accessReference=r.access_ref,
                    expiresAt=_as_utc(r.expires_at).isoformat(),
                    sha256=r.sha256,
                )
                for r in refs
            ],
        )

        # 3. Dispatch task to allowlisted partner
        metadata = {"simulationMode": simulation_mode} if simulation_mode else {}
        task_result = await a2a_client.send_task(
            partner_id=partner_id,
            tenant_id=ctx.tenant_id,
            request_payload=req_payload.model_dump(),
            metadata=metadata,
        )

        partner_task_id = task_result["id"]
        raw_state = task_result.get("state", "submitted")
        mapped_state = raw_state.replace("-", "_")

        request_id = f"ireq_{uuid.uuid4().hex[:12]}"
        insp_req = InspectionRequest(
            request_id=request_id,
            tenant_id=ctx.tenant_id,
            claim_id=claim.claim_id,
            claim_version=claim.version,
            run_id=run_id,
            delegation_id=delegation.delegation_id,
            partner_id=partner_id,
            partner_task_id=partner_task_id,
            a2a_state=mapped_state,
            instructions=instructions,
            timeout_seconds=timeout_seconds,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        db.add(insp_req)
        db.add(
            AuditLog(
                audit_id=f"aud_{uuid.uuid4().hex[:12]}",
                tenant_id=ctx.tenant_id,
                actor_id=ctx.actor_id,
                actor_type="adjuster",
                claim_id=claim.claim_id,
                run_id=run_id,
                event_type="a2a.task_dispatched",
                versions={
                    "partner_id": partner_id,
                    "partner_task_id": partner_task_id,
                    "delegation_id": delegation.delegation_id,
                    "claim_version": claim.version,
                },
                decision=mapped_state,
            )
        )
        await db.commit()

        # 4. Process immediate terminal or challenge states right away
        return await InspectionService._process_task_snapshot(db, ctx, insp_req, task_result)

    @staticmethod
    async def poll_inspection(
        db: AsyncSession,
        ctx: TenantContext,
        request_id: str,
        a2a_client: A2AClient,
        extra_params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        insp_req = (
            await db.execute(
                select(InspectionRequest).where(
                    InspectionRequest.tenant_id == ctx.tenant_id,
                    InspectionRequest.request_id == request_id,
                )
            )
        ).scalars().first()
        if not insp_req:
            raise ProblemException(
                status=404,
                code="INSPECTION_REQUEST_NOT_FOUND",
                title="Inspection Request Not Found",
                detail="Inspection request not found",
            )

        task_result = await a2a_client.get_task(
            partner_id=insp_req.partner_id,
            tenant_id=ctx.tenant_id,
            partner_task_id=insp_req.partner_task_id,
            extra_params=extra_params,
        )
        return await InspectionService._process_task_snapshot(db, ctx, insp_req, task_result)

    @staticmethod
    async def _process_task_snapshot(
        db: AsyncSession,
        ctx: TenantContext,
        insp_req: InspectionRequest,
        task_result: Dict[str, Any],
    ) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        raw_state = task_result.get("state", "working")
        mapped_state = raw_state.replace("-", "_")

        claim = (
            await db.execute(
                select(Claim).where(
                    Claim.tenant_id == ctx.tenant_id, Claim.claim_id == insp_req.claim_id
                )
            )
        ).scalars().first()

        # Timeout check for active states (120s demo setting)
        elapsed = (now - _as_utc(insp_req.created_at)).total_seconds()
        if mapped_state in {"submitted", "working"} and elapsed > insp_req.timeout_seconds:
            insp_req.a2a_state = "timed_out"
            insp_req.updated_at = now
            if claim and claim.status != "resolved":
                claim.status = "adjuster_review"
            db.add(
                AuditLog(
                    audit_id=f"aud_{uuid.uuid4().hex[:12]}",
                    tenant_id=ctx.tenant_id,
                    actor_id=ctx.actor_id,
                    actor_type="system",
                    claim_id=insp_req.claim_id,
                    run_id=insp_req.run_id,
                    event_type="a2a.task_timed_out",
                    versions={
                        "partner_task_id": insp_req.partner_task_id,
                        "timeout_seconds": insp_req.timeout_seconds,
                    },
                    decision="adjuster_review",
                )
            )
            await db.commit()
            return InspectionService._serialize_request(insp_req, workflow_substate="adjuster_review")

        # MVP MUST NOT auto-consent on partner authorization challenges
        if mapped_state == "auth_required":
            insp_req.a2a_state = "auth_required"
            insp_req.updated_at = now
            if claim and claim.status != "resolved":
                claim.status = "adjuster_review"
            db.add(
                AuditLog(
                    audit_id=f"aud_{uuid.uuid4().hex[:12]}",
                    tenant_id=ctx.tenant_id,
                    actor_id=ctx.actor_id,
                    actor_type="system",
                    claim_id=insp_req.claim_id,
                    run_id=insp_req.run_id,
                    event_type="a2a.auth_challenge_escalated",
                    versions={"partner_task_id": insp_req.partner_task_id},
                    decision="escalated_human_review",
                    override_reason="Partner requested auth consent; MVP stops and escalates without auto-consent.",
                )
            )
            await db.commit()
            return InspectionService._serialize_request(insp_req, workflow_substate="adjuster_review")

        if mapped_state in {"submitted", "working"}:
            insp_req.a2a_state = mapped_state
            insp_req.updated_at = now
            await db.commit()
            return InspectionService._serialize_request(insp_req, workflow_substate="awaiting_partner")

        if mapped_state in {"input_required", "failed", "canceled"}:
            insp_req.a2a_state = mapped_state
            insp_req.updated_at = now
            if claim and claim.status != "resolved":
                claim.status = "adjuster_review"
            await db.commit()
            return InspectionService._serialize_request(insp_req, workflow_substate="adjuster_review")

        if mapped_state == "completed":
            report_row, deduplicated = await InspectionService._validate_and_ingest_report(
                db, ctx, insp_req, claim, task_result
            )
            return InspectionService._serialize_request(
                insp_req,
                workflow_substate="adjuster_review",
                report=report_row,
                deduplicated=deduplicated,
            )

        raise ProblemException(
            status=502,
            code="A2A_UNKNOWN_STATE",
            title="Unknown Partner State",
            detail=f"Unexpected A2A task state: {raw_state}",
        )

    @staticmethod
    async def _validate_and_ingest_report(
        db: AsyncSession,
        ctx: TenantContext,
        insp_req: InspectionRequest,
        claim: Optional[Claim],
        task_result: Dict[str, Any],
    ) -> Tuple[InspectionReport, bool]:
        artifacts = task_result.get("artifacts") or []
        if len(artifacts) != 1:
            raise ProblemException(
                status=422,
                code="INVALID_PARTNER_REPORT",
                title="Invalid Partner Report",
                detail="Completed inspection task must contain exactly one JSON report artifact",
            )

        artifact = artifacts[0]
        if artifact.get("mimeType") != "application/json":
            db.add(
                AuditLog(
                    audit_id=f"aud_{uuid.uuid4().hex[:12]}",
                    tenant_id=ctx.tenant_id,
                    actor_id="system_a2a",
                    actor_type="system",
                    claim_id=insp_req.claim_id,
                    run_id=insp_req.run_id,
                    event_type="a2a.report_rejected",
                    versions={"partner_task_id": insp_req.partner_task_id},
                    decision="rejected",
                    override_reason=f"Unexpected artifact MIME type: {artifact.get('mimeType')}",
                )
            )
            await db.commit()
            raise ProblemException(
                status=422,
                code="UNEXPECTED_ARTIFACT_MIME",
                title="Unexpected Artifact MIME Type",
                detail=f"Expected application/json artifact, got {artifact.get('mimeType')}",
            )

        try:
            report = InspectionReportPayload.model_validate(artifact.get("data"))
        except ValidationError as ve:
            raise ProblemException(
                status=422,
                code="INVALID_PARTNER_REPORT",
                title="Invalid Partner Report Schema",
                detail=str(ve),
            )

        # Verify delegation & claim revision match
        if report.delegationId != insp_req.delegation_id:
            raise ProblemException(
                status=422,
                code="DELEGATION_MISMATCH",
                title="Delegation Mismatch",
                detail="Report delegationId does not match inspection request",
            )

        # Verify every cited evidenceId belongs to the delegated claim evidence
        delegation = (
            await db.execute(
                select(PartnerDelegation).where(
                    PartnerDelegation.tenant_id == ctx.tenant_id,
                    PartnerDelegation.delegation_id == insp_req.delegation_id,
                )
            )
        ).scalars().first()
        allowed_evidence = set(delegation.evidence_ids if delegation else [])
        for obs in report.observations:
            for eid in obs.evidenceIds:
                if eid not in allowed_evidence:
                    raise ProblemException(
                        status=422,
                        code="FOREIGN_EVIDENCE_REFERENCE",
                        title="Foreign Evidence Reference",
                        detail=f"Partner report referenced undelegated evidenceId '{eid}'",
                    )

        # Deduplicate by (tenant_id, partner_id, partner_task_id, report_id, revision)
        existing = (
            await db.execute(
                select(InspectionReport).where(
                    InspectionReport.tenant_id == ctx.tenant_id,
                    InspectionReport.partner_id == insp_req.partner_id,
                    InspectionReport.partner_task_id == insp_req.partner_task_id,
                    InspectionReport.report_id == report.report_id if hasattr(report, "report_id") else InspectionReport.report_id == report.reportId,
                    InspectionReport.revision == report.revision,
                )
            )
        ).scalars().first()
        if existing is not None:
            return existing, True

        canonical_json = json.dumps(report.model_dump(), sort_keys=True)
        report_sha256 = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

        # Check if this report is late (after timeout OR after claim already resolved)
        is_late = insp_req.a2a_state == "timed_out" or (claim is not None and claim.status == "resolved")

        delimited_observations = [
            {
                "text": delimit_partner_text(obs.text),
                "evidenceIds": obs.evidenceIds,
            }
            for obs in report.observations
        ]

        row = InspectionReport(
            id=f"irpt_{uuid.uuid4().hex[:12]}",
            tenant_id=ctx.tenant_id,
            claim_id=insp_req.claim_id,
            claim_version=insp_req.claim_version,
            delegation_id=insp_req.delegation_id,
            partner_id=insp_req.partner_id,
            partner_task_id=insp_req.partner_task_id,
            report_id=report.reportId,
            revision=report.revision,
            report_sha256=report_sha256,
            observations=delimited_observations,
            missing_information=[delimit_partner_text(m) for m in report.missingInformation],
            limitations=[delimit_partner_text(lim) for lim in report.limitations],
            is_late=is_late,
        )
        db.add(row)
        insp_req.a2a_state = "completed"
        insp_req.updated_at = datetime.now(timezone.utc)
        if delegation:
            delegation.status = "completed"

        # Material new evidence (late report after approval) invalidates stale approval -> adjuster_review
        # NEVER silently alters ClaimResolution!
        audit_event = "a2a.report_ingested"
        override_reason = None
        if claim is not None:
            if claim.status == "resolved":
                claim.version += 1
                claim.status = "adjuster_review"
                audit_event = "a2a.late_report_invalidated_approval"
                override_reason = "Late inspection report appended as evidence; stale human approval invalidated for re-review."
            else:
                claim.status = "adjuster_review"

        db.add(
            AuditLog(
                audit_id=f"aud_{uuid.uuid4().hex[:12]}",
                tenant_id=ctx.tenant_id,
                actor_id=insp_req.partner_id,
                actor_type="system",
                claim_id=insp_req.claim_id,
                run_id=insp_req.run_id,
                event_type=audit_event,
                versions={
                    "partner_task_id": insp_req.partner_task_id,
                    "report_id": report.reportId,
                    "report_revision": report.revision,
                    "report_sha256": report_sha256,
                    "is_late": is_late,
                },
                decision="adjuster_review",
                override_reason=override_reason,
            )
        )
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            dup = (
                await db.execute(
                    select(InspectionReport).where(
                        InspectionReport.tenant_id == ctx.tenant_id,
                        InspectionReport.partner_id == insp_req.partner_id,
                        InspectionReport.partner_task_id == insp_req.partner_task_id,
                        InspectionReport.report_id == report.reportId,
                        InspectionReport.revision == report.revision,
                    )
                )
            ).scalars().first()
            return dup, True

        return row, False

    @staticmethod
    async def cancel_inspection(
        db: AsyncSession,
        ctx: TenantContext,
        request_id: str,
        a2a_client: A2AClient,
    ) -> Dict[str, Any]:
        insp_req = (
            await db.execute(
                select(InspectionRequest).where(
                    InspectionRequest.tenant_id == ctx.tenant_id,
                    InspectionRequest.request_id == request_id,
                )
            )
        ).scalars().first()
        if not insp_req:
            raise ProblemException(
                status=404,
                code="INSPECTION_REQUEST_NOT_FOUND",
                title="Inspection Request Not Found",
                detail="Inspection request not found",
            )

        await a2a_client.cancel_task(insp_req.partner_id, ctx.tenant_id, insp_req.partner_task_id)
        await DelegationService.revoke_delegation(db, ctx.tenant_id, insp_req.delegation_id)

        insp_req.a2a_state = "canceled"
        insp_req.updated_at = datetime.now(timezone.utc)
        claim = (
            await db.execute(
                select(Claim).where(
                    Claim.tenant_id == ctx.tenant_id, Claim.claim_id == insp_req.claim_id
                )
            )
        ).scalars().first()
        if claim and claim.status != "resolved":
            claim.status = "adjuster_review"

        db.add(
            AuditLog(
                audit_id=f"aud_{uuid.uuid4().hex[:12]}",
                tenant_id=ctx.tenant_id,
                actor_id=ctx.actor_id,
                actor_type="adjuster",
                claim_id=insp_req.claim_id,
                run_id=insp_req.run_id,
                event_type="a2a.task_canceled",
                versions={
                    "partner_task_id": insp_req.partner_task_id,
                    "delegation_id": insp_req.delegation_id,
                },
                decision="canceled",
                override_reason="Cancellation revokes future access refs; does not guarantee partner erased already-delivered data.",
            )
        )
        await db.commit()
        return InspectionService._serialize_request(insp_req, workflow_substate="adjuster_review")

    @staticmethod
    async def list_inspections(
        db: AsyncSession, ctx: TenantContext, claim_id: str
    ) -> Dict[str, Any]:
        reqs = list(
            (
                await db.execute(
                    select(InspectionRequest).where(
                        InspectionRequest.tenant_id == ctx.tenant_id,
                        InspectionRequest.claim_id == claim_id,
                    )
                )
            ).scalars().all()
        )
        reports = list(
            (
                await db.execute(
                    select(InspectionReport).where(
                        InspectionReport.tenant_id == ctx.tenant_id,
                        InspectionReport.claim_id == claim_id,
                    )
                )
            ).scalars().all()
        )
        return {
            "claimId": claim_id,
            "requests": [InspectionService._serialize_request(r) for r in reqs],
            "reports": [
                {
                    "id": rp.id,
                    "reportId": rp.report_id,
                    "revision": rp.revision,
                    "partnerId": rp.partner_id,
                    "partnerTaskId": rp.partner_task_id,
                    "delegationId": rp.delegation_id,
                    "reportSha256": rp.report_sha256,
                    "observations": rp.observations,
                    "missingInformation": rp.missing_information,
                    "limitations": rp.limitations,
                    "isLate": rp.is_late,
                }
                for rp in reports
            ],
        }

    @staticmethod
    def _serialize_request(
        insp_req: InspectionRequest,
        workflow_substate: Optional[str] = None,
        report: Optional[InspectionReport] = None,
        deduplicated: bool = False,
    ) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "requestId": insp_req.request_id,
            "claimId": insp_req.claim_id,
            "claimVersion": insp_req.claim_version,
            "delegationId": insp_req.delegation_id,
            "partnerId": insp_req.partner_id,
            "partnerTaskId": insp_req.partner_task_id,
            "a2aState": insp_req.a2a_state,
            "workflowSubstate": workflow_substate or (
                "awaiting_partner" if insp_req.a2a_state in {"submitted", "working"} else "adjuster_review"
            ),
            "deduplicated": deduplicated,
        }
        if report is not None:
            out["report"] = {
                "id": report.id,
                "reportId": report.report_id,
                "revision": report.revision,
                "reportSha256": report.report_sha256,
                "observations": report.observations,
                "missingInformation": report.missing_information,
                "limitations": report.limitations,
                "isLate": report.is_late,
            }
        return out
