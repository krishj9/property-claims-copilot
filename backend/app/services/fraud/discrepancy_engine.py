from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

TIER2_RULES_VERSION = "1.0.0"

class DiscrepancyEngine:
    @staticmethod
    def evaluate_rules(
        facts: Dict[str, Any],
        policy_limits: Dict[str, Any],
        evidence_ids: List[str],
    ) -> List[Dict[str, Any]]:
        """Run Tier 2 versioned starter rules. Every rule emits code, evidenceIds,
        detail, and benign alternative explanations per master-spec §8."""
        signals = []

        loss_date_str = facts.get("loss_date")
        loss_desc = (facts.get("loss_description") or "").lower()
        claimed_amount = float(facts.get("claimed_amount") or 0.0)
        eff_from_str = policy_limits.get("effective_from")
        eff_to_str = policy_limits.get("effective_to")

        # 1. Rule: DATE_CONTRADICTION
        # Check if loss date contradicts policy dates or narrative mentions prior dates
        date_conflict = False
        conflict_detail = ""

        if loss_date_str and eff_from_str and eff_to_str:
            try:
                loss_dt = datetime.fromisoformat(loss_date_str.replace("Z", "+00:00"))
                eff_from = datetime.fromisoformat(eff_from_str.replace("Z", "+00:00"))
                eff_to = datetime.fromisoformat(eff_to_str.replace("Z", "+00:00"))
                if not (eff_from <= loss_dt <= eff_to):
                    date_conflict = True
                    conflict_detail = f"Loss date {loss_dt.date()} precedes inception or follows expiration of policy term ({eff_from.date()} to {eff_to.date()})."
            except Exception:
                pass

        # Textual date contradiction check
        if "months ago" in loss_desc or "last year" in loss_desc or "happened in 2021" in loss_desc:
            date_conflict = True
            conflict_detail = "Narrative indicates loss occurred significantly earlier than reported loss date."

        if date_conflict:
            signals.append({
                "code": "DATE_CONTRADICTION",
                "evidenceIds": evidence_ids[:2] if evidence_ids else [],
                "detail": conflict_detail,
                "benignAlternatives": [
                    "Typographical error during FNOL intake date selection",
                    "Gradual discovery of hidden damage from prior seasonal freeze",
                    "Policyholder confused date of discovery with date of original incident",
                ],
            })

        # 2. Rule: AMOUNT_MISMATCH
        # Check if claimed amount exceeds dwelling/property limit by > 25%
        dwelling_limit = float(policy_limits.get("dwelling", 350000.0))
        max_allowable = dwelling_limit * 1.25

        if claimed_amount > max_allowable:
            signals.append({
                "code": "AMOUNT_MISMATCH",
                "evidenceIds": evidence_ids[:2] if evidence_ids else [],
                "detail": f"Claimed amount (${claimed_amount:,.2f}) exceeds total policy dwelling coverage limit (${dwelling_limit:,.2f}) by >25%.",
                "benignAlternatives": [
                    "Initial rough estimate submitted before professional contractor scoping",
                    "Inadvertent inclusion of land value or undamaged neighboring property",
                    "Unfamiliarity with policy coverage limits and deductible provisions",
                ],
            })

        # 3. Rule: MISSING_REQUIRED_INFO
        # Check if loss description is trivial / missing, or zero evidence items provided
        missing_fields = []
        if not facts.get("peril") or facts.get("peril") == "other":
            missing_fields.append("specific peril")
        if len(loss_desc.strip()) < 10:
            missing_fields.append("loss narrative details")
        if not evidence_ids:
            missing_fields.append("supporting photo/document evidence")

        if missing_fields:
            signals.append({
                "code": "MISSING_REQUIRED_INFO",
                "evidenceIds": [],
                "detail": f"Incomplete intake information: missing {', '.join(missing_fields)}.",
                "benignAlternatives": [
                    "Policyholder in active evacuation or temporary housing without records",
                    "Senior or non-technical claimant requiring telephone adjuster assistance",
                    "Awaiting initial adjuster on-site physical inspection",
                ],
            })

        return signals
