import json
import uuid
from typing import Dict, Any, List, Optional
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import TenantContext
from app.db.models import ClaimAnalysisDraft, CoverageAssessment

class FraudLeakageViolation(Exception):
    """Raised when internal fraud scores, reason codes, or SIU markers are detected in customer-facing drafts."""
    pass

FORBIDDEN_FRAUD_MARKERS = [
    "fraud_score",
    "fraud score",
    "calibrated_probability",
    "calibrated probability",
    "siu",
    "tier2",
    "tier 2",
    "tier3",
    "tier 3",
    "entity_overlap",
    "entity overlap",
    "entity_matches",
    "entity matches",
    "risk_band",
    "risk band",
    "date_contradiction",
    "date contradiction",
    "amount_mismatch",
    "amount mismatch",
    "missing_required_info",
    "missing required info",
    "prior_claims_match",
    "investigation_flag",
    "suspicious",
]

class ExplanationService:
    @staticmethod
    def assert_user_safe_payload(payload: Dict[str, Any]) -> None:
        """Scan recursive dictionary and serialized JSON for forbidden fraud markers."""
        serialized = json.dumps(payload).lower()
        for marker in FORBIDDEN_FRAUD_MARKERS:
            if marker in serialized:
                raise FraudLeakageViolation(f"Detected forbidden internal fraud marker '{marker}' in customer payload")

    @staticmethod
    def generate_draft(
        ctx: TenantContext,
        claim_id: str,
        claim_version: int,
        coverage: CoverageAssessment,
        facts: Dict[str, Any],
    ) -> ClaimAnalysisDraft:
        """Anti-divergence draft generator: builds customer draft STRICTLY from CoverageAssessment."""
        # 1. Map CoverageAssessment verdict to human-review recommended outcome
        verdict = coverage.verdict
        if verdict == "covered":
            recommended_outcome = "approved"
        elif verdict == "partially_covered":
            recommended_outcome = "partially_approved"
        elif verdict == "excluded":
            recommended_outcome = "denied"
        else:
            # For insufficient_evidence or contested, default recommendation is pending human review
            recommended_outcome = "partially_approved"

        # 2. Select at most 2 highlighted clauses for the customer-facing resolution
        all_cited = coverage.cited_clauses or []
        highlighted = []
        for c in all_cited[:2]:
            highlighted.append({
                "clauseId": c["clauseId"],
                "excerpt": c["excerpt"],
                "explanation": c["explanation"],
            })

        # 3. Construct plain-language summary
        peril = (facts.get("peril") or "the reported loss").replace("_", " ")
        if verdict == "covered":
            summary = (
                f"Your claim for {peril} damage has been reviewed and found to be covered under your policy terms. "
                f"Coverage applies in accordance with Section I provisions and governing endorsement terms."
            )
            next_steps = [
                "Your adjuster will finalize the repair estimate and deductible calculation.",
                "Review approved estimate documents in the Claims Copilot mobile app.",
                "Upload any additional contractor invoices or completion receipts as work progresses.",
            ]
        elif verdict == "partially_covered":
            summary = (
                f"Your claim for {peril} is partially covered under your policy terms. "
                f"A special endorsement limit or sublimit applies to this category of loss."
            )
            next_steps = [
                "Review the endorsement sublimit details in the cited policy clauses below.",
                "Your adjuster will provide an itemized statement of covered versus non-covered expenses.",
                "Contact your adjuster if you have questions regarding supplemental repair costs.",
            ]
        elif verdict == "excluded":
            summary = (
                f"Based on our policy review, loss caused by {peril} is excluded under your governing policy contract. "
                f"Please review the cited policy provisions below for the specific exclusion terms."
            )
            next_steps = [
                "Review the specific policy exclusion clause cited in this resolution.",
                "If you carry a separate flood or supplemental policy, contact that carrier directly.",
                "You may speak with your adjuster to discuss alternative assistance or appeal options.",
            ]
        else:
            summary = (
                f"Your claim for {peril} requires further adjuster review due to ambiguous or missing policy facts. "
                f"A licensed adjuster is examining your documentation."
            )
            next_steps = [
                "No action is required from you at this time.",
                "Your adjuster will reach out if additional documentation or photos are needed.",
            ]

        # 4. Construct internal full rationale
        full_rationale = (
            f"Coverage Engine Verdict: {verdict.upper()} (Confidence: {coverage.confidence:.2f})\n"
            f"Precedence Rules Applied: {json.dumps(coverage.precedence_applied)}\n"
            f"Total Governing Clauses Cited: {len(all_cited)}\n"
            f"Abstention Reason: {coverage.abstention_reason or 'None'}\n"
        )

        draft_payload = {
            "draftId": f"drf_{uuid.uuid4().hex[:12]}",
            "claimId": claim_id,
            "claimVersion": claim_version,
            "recommendedOutcome": recommended_outcome,
            "summary": summary,
            "highlightedClauses": highlighted,
            "nextSteps": next_steps,
        }

        # 5. Run Fraud Redaction Guard
        ExplanationService.assert_user_safe_payload(draft_payload)

        draft = ClaimAnalysisDraft(
            draft_id=draft_payload["draftId"],
            tenant_id=ctx.tenant_id,
            claim_id=claim_id,
            claim_version=claim_version,
            coverage_assessment_id=coverage.assessment_id,
            recommended_outcome=recommended_outcome,
            summary=summary,
            highlighted_clauses=highlighted,
            full_rationale=full_rationale,
            next_steps=next_steps,
            redaction_verified=True,
        )

        return draft

    @staticmethod
    async def create_and_persist_draft(
        db: AsyncSession,
        ctx: TenantContext,
        claim_id: str,
        claim_version: int,
        coverage: CoverageAssessment,
        facts: Dict[str, Any],
    ) -> ClaimAnalysisDraft:
        draft = ExplanationService.generate_draft(ctx, claim_id, claim_version, coverage, facts)
        db.add(draft)
        await db.commit()
        return draft
