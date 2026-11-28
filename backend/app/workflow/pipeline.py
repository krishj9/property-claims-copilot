import time
import uuid
from typing import Dict, Any, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from langgraph.graph import StateGraph, END

from app.auth import TenantContext
from app.db.models import Claim, Policy, EvidenceItem, AuditLog, ClaimAnalysisDraft, CoverageAssessment, FraudAssessment
from app.workflow.state import ClaimWorkflowState
from app.workflow.checkpointer import WorkflowCheckpointer
from app.services.retrieval_service import RetrievalService
from app.services.coverage_service import CoverageService
from app.services.fraud.fraud_service import FraudService
from app.services.explanation_service import ExplanationService

class ClaimAssessmentPipeline:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.graph = self._build_graph()

    def _build_graph(self):
        builder = StateGraph(ClaimWorkflowState)

        builder.add_node("load_snapshot", self._node_load_snapshot)
        builder.add_node("extract_facts", self._node_extract_facts)
        builder.add_node("evaluate_coverage", self._node_evaluate_coverage)
        builder.add_node("screen_fraud", self._node_screen_fraud)
        builder.add_node("triage_and_route", self._node_triage_and_route)
        builder.add_node("draft_explanation", self._node_draft_explanation)
        builder.add_node("persist_for_human_review", self._node_persist_for_human_review)
        builder.add_node("human_fallback", self._node_human_fallback)

        builder.set_entry_point("load_snapshot")

        builder.add_edge("load_snapshot", "extract_facts")
        builder.add_edge("extract_facts", "evaluate_coverage")
        builder.add_edge("evaluate_coverage", "screen_fraud")
        builder.add_edge("screen_fraud", "triage_and_route")
        builder.add_edge("triage_and_route", "draft_explanation")
        builder.add_edge("draft_explanation", "persist_for_human_review")
        builder.add_edge("persist_for_human_review", END)
        builder.add_edge("human_fallback", END)

        return builder.compile()

    # -------------------------------- Nodes --------------------------------
    async def _node_load_snapshot(self, state: ClaimWorkflowState) -> Dict[str, Any]:
        t0 = time.time()
        ctx = TenantContext(tenant_id=state.tenant_id, actor_id=state.actor_id, role="system")
        claim = (
            await self.db.execute(
                select(Claim).where(Claim.tenant_id == state.tenant_id, Claim.claim_id == state.claim_id)
            )
        ).scalars().first()

        if not claim:
            raise ValueError(f"Claim {state.claim_id} not found for tenant {state.tenant_id}")

        snapshot = claim.snapshot or {}
        policy_id = snapshot.get("policyId")

        policy = (
            await self.db.execute(
                select(Policy).where(Policy.tenant_id == state.tenant_id, Policy.policy_id == policy_id)
            )
        ).scalars().first()

        policy_version = policy.version if policy else "2024.1"

        state.policy_id = policy_id
        state.policy_version = policy_version
        state.raw_snapshot = snapshot
        state.step_index += 1

        ms = int((time.time() - t0) * 1000)
        await WorkflowCheckpointer.persist_checkpoint(self.db, state, "load_snapshot", latency_ms=ms)
        return {
            "policy_id": policy_id,
            "policy_version": policy_version,
            "raw_snapshot": snapshot,
            "step_index": state.step_index,
        }

    async def _node_extract_facts(self, state: ClaimWorkflowState) -> Dict[str, Any]:
        t0 = time.time()
        slots = state.raw_snapshot.get("slots", {})

        # Untrusted data delimiters and normalized facts extraction
        facts = {
            "peril": slots.get("peril", "other"),
            "loss_date": slots.get("lossDate"),
            "loss_description": slots.get("lossDescription", ""),
            "claimed_amount": float(slots.get("claimedAmount", 0.0) or 0.0),
            "emergency": bool(slots.get("emergency", False)),
            "property_address": slots.get("propertyAddress", ""),
            "contractor_name": slots.get("contractorName", ""),
            "contact_phone": slots.get("contactPhone", ""),
            "days_since_inception": int(slots.get("daysSinceInception", 365)),
            "prior_claims": int(slots.get("priorClaims", 0)),
        }

        state.extracted_facts = facts
        state.step_index += 1
        ms = int((time.time() - t0) * 1000)
        await WorkflowCheckpointer.persist_checkpoint(self.db, state, "extract_facts", latency_ms=ms)
        return {"extracted_facts": facts, "step_index": state.step_index}

    async def _node_evaluate_coverage(self, state: ClaimWorkflowState) -> Dict[str, Any]:
        t0 = time.time()
        ctx = TenantContext(tenant_id=state.tenant_id, actor_id=state.actor_id, role="system")

        policy = await RetrievalService.resolve_governing_policy(self.db, ctx, state.policy_id)

        query = f"{state.extracted_facts.get('peril')} {state.extracted_facts.get('loss_description')}"
        clauses, snap = await RetrievalService.search_clauses(
            self.db, ctx, state.policy_id, state.policy_version, query, limit=5
        )

        assessment = await CoverageService.evaluate_coverage(
            db=self.db,
            ctx=ctx,
            claim_id=state.claim_id,
            claim_version=state.claim_version,
            extracted_facts=state.extracted_facts,
            governing_policy=policy,
            retrieved_clauses=clauses,
            retrieval_snapshot=snap,
            run_id=state.run_id,
        )

        cov_dict = {
            "assessmentId": assessment.assessment_id,
            "verdict": assessment.verdict,
            "confidence": assessment.confidence,
            "citedClauses": assessment.cited_clauses,
            "entailmentChecks": assessment.entailment_checks,
            "precedenceApplied": assessment.precedence_applied,
            "abstentionReason": assessment.abstention_reason,
        }

        state.retrieved_clauses = clauses
        state.retrieval_snapshot = snap
        state.coverage_assessment = cov_dict
        state.step_index += 1

        ms = int((time.time() - t0) * 1000)
        await WorkflowCheckpointer.persist_checkpoint(self.db, state, "evaluate_coverage", latency_ms=ms)
        return {
            "retrieved_clauses": clauses,
            "retrieval_snapshot": snap,
            "coverage_assessment": cov_dict,
            "step_index": state.step_index,
        }

    async def _node_screen_fraud(self, state: ClaimWorkflowState) -> Dict[str, Any]:
        t0 = time.time()
        ctx = TenantContext(tenant_id=state.tenant_id, actor_id=state.actor_id, role="system")
        policy = await RetrievalService.resolve_governing_policy(self.db, ctx, state.policy_id)

        evidence_ids = state.raw_snapshot.get("evidenceIds", [])

        assessment = await FraudService.screen_claim(
            db=self.db,
            ctx=ctx,
            claim_id=state.claim_id,
            claim_version=state.claim_version,
            facts=state.extracted_facts,
            governing_policy=policy,
            evidence_ids=evidence_ids,
            run_id=state.run_id,
        )

        fraud_dict = {
            "assessmentId": assessment.assessment_id,
            "tabularScore": assessment.tabular_score,
            "calibratedProbability": assessment.calibrated_probability,
            "riskBand": assessment.risk_band,
            "signals": assessment.signals,
            "entityMatches": assessment.entity_matches,
            "limitations": assessment.limitations,
        }

        state.fraud_assessment = fraud_dict
        state.step_index += 1
        ms = int((time.time() - t0) * 1000)
        await WorkflowCheckpointer.persist_checkpoint(self.db, state, "screen_fraud", latency_ms=ms)
        return {"fraud_assessment": fraud_dict, "step_index": state.step_index}

    async def _node_triage_and_route(self, state: ClaimWorkflowState) -> Dict[str, Any]:
        t0 = time.time()
        # Keep coverage, severity, complexity, and fraud risk as separate dimensions (§6)
        cov = state.coverage_assessment or {}
        frd = state.fraud_assessment or {}

        claimed = state.extracted_facts.get("claimed_amount", 0.0)
        severity = "high" if claimed > 50000 else ("medium" if claimed > 10000 else "low")
        complexity = "complex" if len(cov.get("precedenceApplied", [])) > 0 or frd.get("entityMatches") else "standard"
        fraud_risk = frd.get("riskBand", "low")
        coverage_verdict = cov.get("verdict", "insufficient_evidence")

        route = "adjuster_review"
        if coverage_verdict in ["insufficient_evidence", "contested"]:
            route = "needs_info" if cov.get("abstentionReason") == "NO_GOVERNING_CLAUSES_ABOVE_FLOOR" else "adjuster_review"

        dimensions = {
            "coverageDimension": coverage_verdict,
            "severityDimension": severity,
            "complexityDimension": complexity,
            "fraudRiskDimension": fraud_risk,
        }

        state.triage_route = route
        state.triage_dimensions = dimensions
        state.step_index += 1

        ms = int((time.time() - t0) * 1000)
        await WorkflowCheckpointer.persist_checkpoint(self.db, state, "triage_and_route", latency_ms=ms)
        return {"triage_route": route, "triage_dimensions": dimensions, "step_index": state.step_index}

    async def _node_draft_explanation(self, state: ClaimWorkflowState) -> Dict[str, Any]:
        t0 = time.time()
        ctx = TenantContext(tenant_id=state.tenant_id, actor_id=state.actor_id, role="system")

        cov_obj = (
            await self.db.execute(
                select(CoverageAssessment).where(
                    CoverageAssessment.tenant_id == state.tenant_id,
                    CoverageAssessment.claim_id == state.claim_id,
                    CoverageAssessment.claim_version == state.claim_version,
                )
            )
        ).scalars().first()

        draft = ExplanationService.generate_draft(
            ctx=ctx,
            claim_id=state.claim_id,
            claim_version=state.claim_version,
            coverage=cov_obj,
            facts=state.extracted_facts,
        )

        draft_dict = {
            "draftId": draft.draft_id,
            "recommendedOutcome": draft.recommended_outcome,
            "summary": draft.summary,
            "highlightedClauses": draft.highlighted_clauses,
            "fullRationale": draft.full_rationale,
            "nextSteps": draft.next_steps,
        }

        # Persist draft to database
        self.db.add(draft)
        await self.db.commit()

        state.customer_draft = draft_dict
        state.step_index += 1
        ms = int((time.time() - t0) * 1000)
        await WorkflowCheckpointer.persist_checkpoint(self.db, state, "draft_explanation", latency_ms=ms)
        return {"customer_draft": draft_dict, "step_index": state.step_index}

    async def _node_persist_for_human_review(self, state: ClaimWorkflowState) -> Dict[str, Any]:
        t0 = time.time()
        # Update Claim status to adjuster_review
        claim = (
            await self.db.execute(
                select(Claim).where(Claim.tenant_id == state.tenant_id, Claim.claim_id == state.claim_id)
            )
        ).scalars().first()

        if claim:
            claim.status = state.triage_route  # adjuster_review or needs_info

        # Record in append-only AuditLog with full versioning
        self.db.add(
            AuditLog(
                audit_id=f"aud_{uuid.uuid4().hex[:12]}",
                tenant_id=state.tenant_id,
                actor_id="system_workflow",
                actor_type="system",
                claim_id=state.claim_id,
                run_id=state.run_id,
                event_type="claim.analysis_completed",
                versions={
                    "claim_version": state.claim_version,
                    "corpus_version": state.policy_version,
                    "model_version": state.coverage_assessment.get("modelVersion", "deterministic-v2.0"),
                    "feature_version": "v1.0-predecision-only",
                    "routing_config_version": "1.0",
                },
                decision=state.triage_route,
            )
        )
        await self.db.commit()

        state.step_index += 1
        ms = int((time.time() - t0) * 1000)
        await WorkflowCheckpointer.persist_checkpoint(self.db, state, "persist_for_human_review", latency_ms=ms)
        return {"step_index": state.step_index}

    async def _node_human_fallback(self, state: ClaimWorkflowState) -> Dict[str, Any]:
        """Emergency safe fallback: marks claim for review without defaulting to covered or low-risk."""
        state.triage_route = "human_fallback"
        claim = (
            await self.db.execute(
                select(Claim).where(Claim.tenant_id == state.tenant_id, Claim.claim_id == state.claim_id)
            )
        ).scalars().first()
        if claim:
            claim.status = "adjuster_review"

        self.db.add(
            AuditLog(
                audit_id=f"aud_{uuid.uuid4().hex[:12]}",
                tenant_id=state.tenant_id,
                actor_id="system_workflow",
                actor_type="system",
                claim_id=state.claim_id,
                run_id=state.run_id,
                event_type="claim.analysis_fallback",
                versions={"claim_version": state.claim_version},
                decision="human_fallback",
                override_reason="AGENT_ERROR: Pipeline routed to manual adjuster review due to unrecoverable exception",
            )
        )
        await self.db.commit()
        await WorkflowCheckpointer.persist_checkpoint(self.db, state, "human_fallback", status="failed_fallback")
        return {"triage_route": "human_fallback"}

    async def run(self, state: ClaimWorkflowState) -> ClaimWorkflowState:
        """Run workflow graph with 3x retry on transient failures and structured fallback."""
        max_retries = 3
        for attempt in range(max_retries):
            try:
                res = await self.graph.ainvoke(state)
                if isinstance(res, dict):
                    return ClaimWorkflowState(**res)
                return res
            except Exception as e:
                state.errors.append(str(e))
                if attempt == max_retries - 1:
                    # Fallback node invocation
                    await self._node_human_fallback(state)
                    return state
                time.sleep(0.05 * (attempt + 1))
        return state
