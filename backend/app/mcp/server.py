import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header
from mcp.server.mcpserver import MCPServer
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import ProblemException, TenantContext
from app.db.models import AuditLog, Claim, EvidenceItem, FraudAssessment, PartnerDelegation
from app.db.session import AsyncSessionLocal, get_db
from app.mcp.auth import ALLOWED_MCP_TOOLS, authenticate_mcp_token, authorize_mcp_tool
from app.mcp.schemas import (
    ClaimEvidenceMetadata,
    GetClaimEvidenceInput,
    GetClaimEvidenceOutput,
    GetPolicySnapshotInput,
    GetPolicySnapshotOutput,
    PolicyClauseHit,
    ScreenClaimFraudInput,
    ScreenClaimFraudOutput,
    SearchPolicyClausesInput,
    SearchPolicyClausesOutput,
)
from app.services.claim_service import ClaimService
from app.services.fraud.fraud_service import FraudService
from app.services.policy_service import PolicyService
from app.services.retrieval_service import RetrievalService

# Official pinned MCP SDK (mcp==2.3.0) server instance registering ONLY the 4 allowlisted tools.
mcp_server = MCPServer(
    name="claims-copilot-mcp",
    instructions="Read-only allowlisted insurance capability tools. Tenant and actor derived at transport boundary.",
)


async def _record_mcp_audit(
    db: AsyncSession,
    tenant_id: str,
    actor_id: str,
    actor_role: str,
    tool_name: str,
    decision: str,
    claim_id: Optional[str] = None,
    detail: Optional[str] = None,
) -> None:
    db.add(
        AuditLog(
            audit_id=f"aud_{uuid.uuid4().hex[:12]}",
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_type=actor_role if actor_role in {"user", "adjuster", "system"} else "system",
            claim_id=claim_id,
            run_id=None,
            event_type="mcp.tool_called" if decision == "allowed" else "mcp.tool_denied",
            versions={"mcp_tool": tool_name, "mcp_contract_version": "2.2.0"},
            decision=decision,
            override_reason=detail,
        )
    )
    await db.commit()


class MCPToolService:
    """Thin adapter delegating strictly to shared services in app/services/."""

    @staticmethod
    async def dispatch(
        db: AsyncSession,
        ctx: TenantContext,
        tool_name: str,
        arguments: Dict[str, Any],
    ) -> Dict[str, Any]:
        # 1. Enforce allowlist and RBAC
        try:
            authorize_mcp_tool(ctx, tool_name)
        except ProblemException as exc:
            await _record_mcp_audit(
                db,
                tenant_id=ctx.tenant_id,
                actor_id=ctx.actor_id,
                actor_role=ctx.role,
                tool_name=tool_name,
                decision="denied",
                detail=exc.code,
            )
            raise

        # 2. Execute allowlisted read-only tool
        try:
            if tool_name == "get_policy_snapshot":
                inp = GetPolicySnapshotInput.model_validate(arguments)
                out = await MCPToolService._get_policy_snapshot(db, ctx, inp)
                await _record_mcp_audit(db, ctx.tenant_id, ctx.actor_id, ctx.role, tool_name, "allowed")
                return out.model_dump()

            if tool_name == "search_policy_clauses":
                inp = SearchPolicyClausesInput.model_validate(arguments)
                out = await MCPToolService._search_policy_clauses(db, ctx, inp)
                await _record_mcp_audit(db, ctx.tenant_id, ctx.actor_id, ctx.role, tool_name, "allowed")
                return out.model_dump()

            if tool_name == "get_claim_evidence":
                inp = GetClaimEvidenceInput.model_validate(arguments)
                out = await MCPToolService._get_claim_evidence(db, ctx, inp)
                await _record_mcp_audit(
                    db, ctx.tenant_id, ctx.actor_id, ctx.role, tool_name, "allowed", claim_id=inp.claimId
                )
                return out.model_dump(exclude_none=True)

            if tool_name == "screen_claim_fraud":
                inp = ScreenClaimFraudInput.model_validate(arguments)
                out = await MCPToolService._screen_claim_fraud(db, ctx, inp)
                await _record_mcp_audit(
                    db, ctx.tenant_id, ctx.actor_id, ctx.role, tool_name, "allowed", claim_id=inp.claimId
                )
                return out.model_dump()

            raise ProblemException(
                status=403,
                code="MCP_TOOL_NOT_ALLOWLISTED",
                title="Tool Not Allowlisted",
                detail=f"Unknown MCP tool '{tool_name}'",
            )
        except ValidationError as ve:
            raise ProblemException(
                status=422,
                code="MCP_INVALID_INPUT",
                title="Invalid MCP Tool Input",
                detail=str(ve),
            )

    @staticmethod
    async def _get_policy_snapshot(
        db: AsyncSession, ctx: TenantContext, inp: GetPolicySnapshotInput
    ) -> GetPolicySnapshotOutput:
        policy = await PolicyService.get_policy(db, ctx.tenant_id, inp.policyId)
        return GetPolicySnapshotOutput(
            policyId=policy.policy_id,
            version=policy.version,
            carrierId=policy.carrier_id,
            effectiveFrom=policy.effective_from.isoformat(),
            effectiveTo=policy.effective_to.isoformat(),
            documentIds=list(policy.document_ids or []),
        )

    @staticmethod
    async def _search_policy_clauses(
        db: AsyncSession, ctx: TenantContext, inp: SearchPolicyClausesInput
    ) -> SearchPolicyClausesOutput:
        # Verify policy belongs to tenant before searching clauses
        policy = await PolicyService.get_policy(db, ctx.tenant_id, inp.policyId)
        if policy.version != inp.policyVersion:
            raise ProblemException(
                status=404,
                code="POLICY_VERSION_NOT_FOUND",
                title="Policy Version Not Found",
                detail=f"Policy {inp.policyId} version {inp.policyVersion} not found",
            )
        clauses, _ = await RetrievalService.search_clauses(
            db=db,
            ctx=ctx,
            policy_id=inp.policyId,
            policy_version=inp.policyVersion,
            query=inp.query,
            limit=inp.limit,
        )
        return SearchPolicyClausesOutput(
            clauses=[
                PolicyClauseHit(
                    clauseId=c["clauseId"],
                    documentVersion=c["documentVersion"],
                    page=int(c["page"]),
                    text=c["text"],
                )
                for c in clauses
            ]
        )

    @staticmethod
    async def _get_claim_evidence(
        db: AsyncSession, ctx: TenantContext, inp: GetClaimEvidenceInput
    ) -> GetClaimEvidenceOutput:
        allowed_evidence_ids: Optional[set[str]] = None

        if ctx.role == "partner":
            # Partners may only inspect evidence metadata for active, unexpired claim delegations
            now = datetime.now(timezone.utc)
            delegation = (
                await db.execute(
                    select(PartnerDelegation).where(
                        PartnerDelegation.tenant_id == ctx.tenant_id,
                        PartnerDelegation.claim_id == inp.claimId,
                        PartnerDelegation.partner_id == ctx.actor_id,
                        PartnerDelegation.status == "active",
                    )
                )
            ).scalars().first()
            if not delegation:
                raise ProblemException(
                    status=403,
                    code="DELEGATION_REQUIRED",
                    title="Delegation Required",
                    detail="Partner has no active delegation for this claim",
                )
            exp = delegation.expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp <= now:
                raise ProblemException(
                    status=403,
                    code="DELEGATION_EXPIRED",
                    title="Delegation Expired",
                    detail="Partner delegation has expired",
                )
            allowed_evidence_ids = set(delegation.evidence_ids or [])
        else:
            # Enforces tenant + claimant ownership (adjusters see all tenant claims)
            await ClaimService.load_claim(db, ctx, inp.claimId)

        query = select(EvidenceItem).where(
            EvidenceItem.tenant_id == ctx.tenant_id,
            EvidenceItem.claim_id == inp.claimId,
        )
        items = list((await db.execute(query)).scalars().all())
        if allowed_evidence_ids is not None:
            items = [e for e in items if e.evidence_id in allowed_evidence_ids]

        return GetClaimEvidenceOutput(
            items=[
                ClaimEvidenceMetadata(
                    evidenceId=e.evidence_id,
                    status=e.status,
                    sha256=e.sha256,
                    mediaType=e.media_type,
                    fileName=e.file_name,
                )
                for e in items
            ]
        )

    @staticmethod
    async def _screen_claim_fraud(
        db: AsyncSession, ctx: TenantContext, inp: ScreenClaimFraudInput
    ) -> ScreenClaimFraudOutput:
        # Strictly internal-only & read-only with respect to Claim state
        claim = await ClaimService.load_claim(db, ctx, inp.claimId)
        try:
            requested_version = int(inp.claimVersion)
        except ValueError:
            raise ProblemException(
                status=422,
                code="INVALID_CLAIM_VERSION",
                title="Invalid Claim Version",
                detail="claimVersion must be an integer string",
            )

        existing = (
            await db.execute(
                select(FraudAssessment).where(
                    FraudAssessment.tenant_id == ctx.tenant_id,
                    FraudAssessment.claim_id == claim.claim_id,
                    FraudAssessment.claim_version == requested_version,
                )
            )
        ).scalars().first()

        if existing is not None:
            projected = FraudService.project_mcp_output(existing)
            return ScreenClaimFraudOutput.model_validate(projected)

        # Run read-only screening without mutating Claim status
        snapshot = claim.snapshot or {}
        policy_id = snapshot.get("policyId")
        policy = await PolicyService.get_policy(db, ctx.tenant_id, policy_id)
        slots = snapshot.get("slots", {})
        facts = {
            "peril": slots.get("peril", "other"),
            "loss_date": slots.get("lossDate"),
            "loss_description": slots.get("lossDescription", ""),
            "claimed_amount": float(slots.get("claimedAmount", 0.0) or 0.0),
            "emergency": bool(slots.get("emergency", False)),
            "property_address": slots.get("propertyAddress", ""),
            "contractor_name": slots.get("contractorName", ""),
            "contact_phone": slots.get("contactPhone", ""),
        }
        assessment = await FraudService.screen_claim(
            db=db,
            ctx=ctx,
            claim_id=claim.claim_id,
            claim_version=requested_version,
            facts=facts,
            governing_policy=policy,
            evidence_ids=list(snapshot.get("evidenceIds", [])),
        )
        await db.commit()
        projected = FraudService.project_mcp_output(assessment)
        return ScreenClaimFraudOutput.model_validate(projected)


# --- Register the exact 4 allowlisted tools on the pinned MCP SDK server ---
@mcp_server.tool(name="get_policy_snapshot", description="Read authorized policy version")
async def mcp_get_policy_snapshot(policyId: str, authorization: str = "") -> Dict[str, Any]:
    ctx = await authenticate_mcp_token(authorization)
    async with AsyncSessionLocal() as db:
        return await MCPToolService.dispatch(db, ctx, "get_policy_snapshot", {"policyId": policyId})


@mcp_server.tool(name="search_policy_clauses", description="Search only the authorized governing policy snapshot")
async def mcp_search_policy_clauses(
    policyId: str, policyVersion: str, query: str, limit: int = 10, authorization: str = ""
) -> Dict[str, Any]:
    ctx = await authenticate_mcp_token(authorization)
    async with AsyncSessionLocal() as db:
        return await MCPToolService.dispatch(
            db,
            ctx,
            "search_policy_clauses",
            {"policyId": policyId, "policyVersion": policyVersion, "query": query, "limit": limit},
        )


@mcp_server.tool(name="get_claim_evidence", description="Read metadata, not unrestricted download URLs")
async def mcp_get_claim_evidence(claimId: str, authorization: str = "") -> Dict[str, Any]:
    ctx = await authenticate_mcp_token(authorization)
    async with AsyncSessionLocal() as db:
        return await MCPToolService.dispatch(db, ctx, "get_claim_evidence", {"claimId": claimId})


@mcp_server.tool(name="screen_claim_fraud", description="Internal analytical assessment only, no decision mutation")
async def mcp_screen_claim_fraud(claimId: str, claimVersion: str, authorization: str = "") -> Dict[str, Any]:
    ctx = await authenticate_mcp_token(authorization)
    async with AsyncSessionLocal() as db:
        return await MCPToolService.dispatch(
            db, ctx, "screen_claim_fraud", {"claimId": claimId, "claimVersion": claimVersion}
        )


# --- FastAPI HTTP transport boundary router mounted at /mcp ---
router = APIRouter(prefix="/mcp", tags=["mcp"])


@router.get("/tools")
async def list_mcp_tools(authorization: Optional[str] = Header(None, alias="Authorization")):
    await authenticate_mcp_token(authorization)
    sdk_tools = await mcp_server.list_tools()
    return {
        "contractVersion": "2.2.0",
        "tools": [
            {"name": t.name, "description": t.description}
            for t in sdk_tools
            if t.name in ALLOWED_MCP_TOOLS
        ],
    }


@router.post("/tools/{tool_name}")
async def invoke_mcp_tool(
    tool_name: str,
    arguments: Dict[str, Any],
    authorization: Optional[str] = Header(None, alias="Authorization"),
    db: AsyncSession = Depends(get_db),
):
    ctx = await authenticate_mcp_token(authorization)
    return await MCPToolService.dispatch(db, ctx, tool_name, arguments)
