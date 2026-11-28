import uuid
from typing import Dict, Any, List, Optional
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import TenantContext
from app.db.models import FraudAssessment, Policy
from app.services.fraud.tabular_model import get_fraud_model
from app.services.fraud.discrepancy_engine import DiscrepancyEngine, TIER2_RULES_VERSION
from app.services.fraud.entity_matcher import EntityMatcher

class FraudService:
    @staticmethod
    async def screen_claim(
        db: Optional[AsyncSession],
        ctx: TenantContext,
        claim_id: str,
        claim_version: int,
        facts: Dict[str, Any],
        governing_policy: Policy,
        evidence_ids: List[str],
        run_id: Optional[str] = None,
    ) -> FraudAssessment:
        """Run Tier 1 + Tier 2 + Tier 3 predictive fraud screening.
        INTERNAL ONLY: strictly read-only with respect to customer claim state."""
        # 1. Tier 1: Tabular predictive model
        model = get_fraud_model(ctx.tenant_id)

        dwelling_limit = 350000.0
        if governing_policy and governing_policy.coverage_details:
            dwelling_limit = float(governing_policy.coverage_details.get("dwelling", 350000.0))

        claimed_amount = float(facts.get("claimed_amount", 0.0))
        ratio = round(claimed_amount / dwelling_limit, 4) if dwelling_limit > 0 else 0.0

        tabular_record = {
            "days_since_policy_inception": int(facts.get("days_since_inception", 365)),
            "claimed_amount": claimed_amount,
            "policy_dwelling_limit": dwelling_limit,
            "claimed_amount_to_dwelling_ratio": ratio,
            "prior_claim_count_as_of_loss": int(facts.get("prior_claims", 0)),
            "reporting_delay_days": int(facts.get("reporting_delay", 2)),
            "evidence_count": len(evidence_ids),
            "is_emergency": 1 if facts.get("emergency") else 0,
            "peril_code": 0 if facts.get("peril") == "fire" else (1 if facts.get("peril") == "wind_hail" else 2),
        }

        raw_score, prob, band = model.predict(tabular_record)

        # 2. Tier 2: Discrepancy Engine
        policy_limits = {
            "dwelling": dwelling_limit,
            "effective_from": governing_policy.effective_from.isoformat() if governing_policy else None,
            "effective_to": governing_policy.effective_to.isoformat() if governing_policy else None,
        }
        tier2_signals = DiscrepancyEngine.evaluate_rules(facts, policy_limits, evidence_ids)

        # 3. Tier 3: Entity Matcher
        tier3_matches = []
        if db:
            tier3_matches = await EntityMatcher.match_entities(db, ctx, claim_id, facts)

        # Escalation: If multiple Tier 2 rules trigger or elevated tabular risk, escalate risk band
        final_band = band
        if len(tier2_signals) >= 2 and final_band == "low":
            final_band = "moderate"

        limitations = [
            "Predictive screening is internal analytical assistance; not grounds for claim denial.",
            "Synthetic baseline calibration reflects simulated carrier distributions.",
            "All entity matches and discrepancies require authorized human investigation.",
        ]

        assessment = FraudAssessment(
            assessment_id=f"frd_{uuid.uuid4().hex[:12]}",
            tenant_id=ctx.tenant_id,
            claim_id=claim_id,
            claim_version=claim_version,
            run_id=run_id,
            tabular_score=raw_score,
            calibrated_probability=prob,
            risk_band=final_band,
            model_version=model.model_version,
            feature_version=model.feature_version,
            calibration_version=model.calibration_version,
            threshold_config={
                "operating_threshold": model.threshold,
                "tier2_rules_version": TIER2_RULES_VERSION,
            },
            signals=tier2_signals,
            entity_matches=tier3_matches,
            limitations=limitations,
        )

        if db:
            db.add(assessment)

        return assessment

    @staticmethod
    def project_mcp_output(assessment: FraudAssessment) -> Dict[str, Any]:
        """Project internal assessment to match specs/mcp-tools.json screen_claim_fraud output schema."""
        signals_mcp = [
            {
                "code": s.get("code", "UNKNOWN_SIGNAL"),
                "evidenceIds": s.get("evidenceIds", []),
            }
            for s in assessment.signals
        ]
        return {
            "assessmentId": assessment.assessment_id,
            "claimId": assessment.claim_id,
            "version": str(assessment.claim_version),
            "signals": signals_mcp,
            "limitations": assessment.limitations,
        }
