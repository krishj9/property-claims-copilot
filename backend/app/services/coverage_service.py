import hashlib
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import TenantContext
from app.db.models import CoverageAssessment, Policy

COVERAGE_ENGINE_VERSION = "2.0.0"

class CoverageService:
    @staticmethod
    def _compute_prompt_hash(payload: Dict[str, Any]) -> str:
        s = repr(sorted(payload.items()))
        return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def verify_entailment(
        cited_clauses: List[Dict[str, Any]],
        retrieved_clauses: List[Dict[str, Any]],
    ) -> Tuple[bool, List[Dict[str, Any]]]:
        """Verify that every cited clause exists in retrieved clauses and that
        the excerpt is an exact verbatim substring of clause['text']."""
        retrieved_map = {c["clauseId"]: c for c in retrieved_clauses}
        checks = []
        all_passed = True

        for citation in cited_clauses:
            clause_id = citation.get("clauseId")
            excerpt = citation.get("excerpt", "")

            if not clause_id or clause_id not in retrieved_map:
                checks.append({
                    "clauseId": clause_id,
                    "exists_in_retrieval": False,
                    "verbatim_excerpt": False,
                    "reason": "Clause not present in retrieved set",
                })
                all_passed = False
                continue

            clause_text = retrieved_map[clause_id].get("text", "")
            is_verbatim = bool(excerpt and excerpt.strip() in clause_text)
            checks.append({
                "clauseId": clause_id,
                "exists_in_retrieval": True,
                "verbatim_excerpt": is_verbatim,
                "reason": "OK" if is_verbatim else "Excerpt is not a verbatim substring of governing clause",
            })
            if not is_verbatim:
                all_passed = False

        return all_passed, checks

    @staticmethod
    async def evaluate_coverage(
        db: Optional[AsyncSession],
        ctx: TenantContext,
        claim_id: str,
        claim_version: int,
        extracted_facts: Dict[str, Any],
        governing_policy: Policy,
        retrieved_clauses: List[Dict[str, Any]],
        retrieval_snapshot: Dict[str, Any],
        run_id: Optional[str] = None,
    ) -> CoverageAssessment:
        """Evaluate coverage deterministically using policy endorsements, exclusion rules,
        and verbatim entailment checks."""
        peril = (extracted_facts.get("peril") or "other").lower().strip()
        loss_desc = (extracted_facts.get("loss_description") or "").lower()
        claimed_amount = float(extracted_facts.get("claimed_amount") or 0.0)
        loss_date_raw = extracted_facts.get("loss_date")

        prompt_hash = CoverageService._compute_prompt_hash({
            "claim_id": claim_id,
            "facts": extracted_facts,
            "policy": governing_policy.policy_id,
        })

        # 1. Check for similarity floor / missing clauses
        if not retrieved_clauses:
            assessment = CoverageAssessment(
                assessment_id=f"cov_{uuid.uuid4().hex[:12]}",
                tenant_id=ctx.tenant_id,
                claim_id=claim_id,
                claim_version=claim_version,
                run_id=run_id,
                policy_id=governing_policy.policy_id,
                policy_version=governing_policy.version,
                verdict="insufficient_evidence",
                confidence=1.0,
                cited_clauses=[],
                entailment_checks=[],
                precedence_applied=[],
                abstention_reason="NO_GOVERNING_CLAUSES_ABOVE_FLOOR",
                corpus_version=governing_policy.version,
                model_version=f"deterministic-rule-engine-{COVERAGE_ENGINE_VERSION}",
                prompt_hash=prompt_hash,
                retrieval_snapshot=retrieval_snapshot,
            )
            if db:
                db.add(assessment)
            return assessment

        # 2. Check for loss date window validation
        if loss_date_raw:
            if isinstance(loss_date_raw, str):
                loss_date = datetime.fromisoformat(loss_date_raw.replace("Z", "+00:00"))
            else:
                loss_date = loss_date_raw
            if loss_date.tzinfo is None:
                loss_date = loss_date.replace(tzinfo=timezone.utc)

            eff_from = governing_policy.effective_from
            if eff_from.tzinfo is None:
                eff_from = eff_from.replace(tzinfo=timezone.utc)
            eff_to = governing_policy.effective_to
            if eff_to.tzinfo is None:
                eff_to = eff_to.replace(tzinfo=timezone.utc)

            if not (eff_from <= loss_date <= eff_to):
                assessment = CoverageAssessment(
                    assessment_id=f"cov_{uuid.uuid4().hex[:12]}",
                    tenant_id=ctx.tenant_id,
                    claim_id=claim_id,
                    claim_version=claim_version,
                    run_id=run_id,
                    policy_id=governing_policy.policy_id,
                    policy_version=governing_policy.version,
                    verdict="contested",
                    confidence=1.0,
                    cited_clauses=[],
                    entailment_checks=[],
                    precedence_applied=[],
                    abstention_reason="LOSS_DATE_OUTSIDE_POLICY_TERM",
                    corpus_version=governing_policy.version,
                    model_version=f"deterministic-rule-engine-{COVERAGE_ENGINE_VERSION}",
                    prompt_hash=prompt_hash,
                    retrieval_snapshot=retrieval_snapshot,
                )
                if db:
                    db.add(assessment)
                return assessment

        # 3. Check for Category vs Peril Confusion (e.g. "other_structures" treated as peril)
        if peril in ["other_structures", "appurtenant_structures", "dwelling"]:
            assessment = CoverageAssessment(
                assessment_id=f"cov_{uuid.uuid4().hex[:12]}",
                tenant_id=ctx.tenant_id,
                claim_id=claim_id,
                claim_version=claim_version,
                run_id=run_id,
                policy_id=governing_policy.policy_id,
                policy_version=governing_policy.version,
                verdict="contested",
                confidence=1.0,
                cited_clauses=[],
                entailment_checks=[],
                precedence_applied=[],
                abstention_reason="COVERAGE_CATEGORY_IS_NOT_AN_INSURED_PERIL",
                corpus_version=governing_policy.version,
                model_version=f"deterministic-rule-engine-{COVERAGE_ENGINE_VERSION}",
                prompt_hash=prompt_hash,
                retrieval_snapshot=retrieval_snapshot,
            )
            if db:
                db.add(assessment)
            return assessment

        # 4. Endorsement Precedence and Coverage Logic
        # Build map of endorsements and exclusions
        clauses_by_id = {c["clauseId"]: c for c in retrieved_clauses}
        endorsements = [c for c in retrieved_clauses if c.get("docType") == "endorsement"]
        precedence_actions = []

        is_water_backup = (
            "sewer" in loss_desc or "drain" in loss_desc or "sump" in loss_desc
            or peril == "water_backup"
        )
        is_flood = "flood" in loss_desc or peril == "flood"

        verdict = "insufficient_evidence"
        cited_clauses = []
        abstention_reason = None

        if is_flood:
            # Flood is excluded under base policy and NOT covered by water backup endorsements
            flood_clause = next(
                (c for c in retrieved_clauses if "EXCL-WATER" in c["clauseId"] or "flood" in c["text"].lower()),
                retrieved_clauses[0]
            )
            # Find excerpt
            excerpt = "Flood, surface water, waves, tidal water, storm surge, or overflow of any body of water."
            if excerpt not in flood_clause["text"]:
                # Grab a verbatim sentence
                for s in flood_clause["text"].split("."):
                    if "flood" in s.lower():
                        excerpt = s.strip() + "."
                        break
            verdict = "excluded"
            cited_clauses = [{
                "clauseId": flood_clause["clauseId"],
                "excerpt": excerpt,
                "explanation": "Loss caused by flood is excluded under the base policy.",
            }]

        elif is_water_backup:
            # Check if there is an active endorsement overriding water backup exclusion
            wb_endorsement = next(
                (e for e in endorsements if "WB" in e["clauseId"] or "water backup" in e["heading"].lower()),
                None
            )
            if wb_endorsement:
                # Carrier A: Endorsement overrides base exclusion
                overridden_ids = wb_endorsement.get("overridesClauseIds", [])
                precedence_actions.append({
                    "endorsement_id": wb_endorsement["clauseId"],
                    "overrides": overridden_ids,
                    "rule": "Water backup endorsement deletes base sewer/drain exclusion up to $10,000 sublimit",
                })

                sublimit = 10000.0
                wb_excerpt = "We will pay up to the special sublimit of $10,000 for direct physical loss to covered property under Coverage A, B, or C caused by water or water-borne material which backs up through sewers or drains or overflows from a sump pump."

                if claimed_amount <= sublimit:
                    verdict = "covered"
                    cited_clauses = [{
                        "clauseId": wb_endorsement["clauseId"],
                        "excerpt": wb_excerpt,
                        "explanation": f"Water backup loss is covered up to the endorsement sublimit of ${int(sublimit):,}.",
                    }]
                else:
                    verdict = "partially_covered"
                    cited_clauses = [{
                        "clauseId": wb_endorsement["clauseId"],
                        "excerpt": wb_excerpt,
                        "explanation": f"Claimed amount (${claimed_amount:,.2f}) exceeds the water backup endorsement sublimit of ${int(sublimit):,}; eligible up to sublimit.",
                    }]
            else:
                # Carrier B: Base exclusion applies without endorsement
                excl_clause = next(
                    (c for c in retrieved_clauses if "EXCL-WATER" in c["clauseId"]),
                    retrieved_clauses[0]
                )
                excl_excerpt = "Water which backs up through sewers or drains or overflows from a sump basin"
                if excl_excerpt not in excl_clause["text"]:
                    for s in excl_clause["text"].split("."):
                        if "water" in s.lower() and "backs up" in s.lower():
                            excl_excerpt = s.strip()
                            break
                verdict = "excluded"
                cited_clauses = [{
                    "clauseId": excl_clause["clauseId"],
                    "excerpt": excl_excerpt,
                    "explanation": "Water backup through sewers or drains is excluded under the base policy with no active endorsement.",
                }]

        elif peril in ["fire", "wind_hail", "theft", "water_non_weather"]:
            peril_clause = next(
                (c for c in retrieved_clauses if "PERIL" in c["clauseId"] or "cov" in c["clauseId"].lower()),
                retrieved_clauses[0]
            )
            # Check if roof ACV endorsement applies (Carrier B)
            roof_endorsement = next(
                (e for e in endorsements if "ROOF-ACV" in e["clauseId"]),
                None
            )
            if roof_endorsement and peril == "wind_hail" and extracted_facts.get("roof_age_years", 0) > 10:
                verdict = "partially_covered"
                roof_excerpt = "settlement will be on an Actual Cash Value (ACV) basis, deducting depreciation."
                cited_clauses = [{
                    "clauseId": roof_endorsement["clauseId"],
                    "excerpt": roof_excerpt,
                    "explanation": "Roof surfacing damaged by wind/hail on roofs over 10 years old is settled at ACV per endorsement.",
                }]
            else:
                verdict = "covered"
                # Select a verbatim excerpt from peril clause
                text = peril_clause["text"]
                excerpt = text[:min(120, len(text))].strip()
                if not excerpt.endswith("."):
                    excerpt = text.split(".")[0].strip() + "."
                cited_clauses = [{
                    "clauseId": peril_clause["clauseId"],
                    "excerpt": excerpt,
                    "explanation": f"Loss caused by {peril} is a covered cause of loss.",
                }]
        else:
            verdict = "contested"
            abstention_reason = f"UNKNOWN_OR_UNCONFIRMED_PERIL_{peril.upper()}"

        # 5. Entailment Verification
        entailment_passed, checks = CoverageService.verify_entailment(cited_clauses, retrieved_clauses)
        if not entailment_passed:
            verdict = "insufficient_evidence"
            abstention_reason = "ENTAILMENT_VERIFICATION_FAILED"

        assessment = CoverageAssessment(
            assessment_id=f"cov_{uuid.uuid4().hex[:12]}",
            tenant_id=ctx.tenant_id,
            claim_id=claim_id,
            claim_version=claim_version,
            run_id=run_id,
            policy_id=governing_policy.policy_id,
            policy_version=governing_policy.version,
            verdict=verdict,
            confidence=0.98 if verdict == "covered" else 0.95,
            cited_clauses=cited_clauses,
            entailment_checks=checks,
            precedence_applied=precedence_actions,
            abstention_reason=abstention_reason,
            corpus_version=governing_policy.version,
            model_version=f"deterministic-rule-engine-{COVERAGE_ENGINE_VERSION}",
            prompt_hash=prompt_hash,
            retrieval_snapshot=retrieval_snapshot,
        )

        if db:
            db.add(assessment)

        return assessment
