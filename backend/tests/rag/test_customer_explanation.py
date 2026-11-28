import pytest
from app.auth import TenantContext
from app.db.models import CoverageAssessment
from app.services.explanation_service import ExplanationService, FraudLeakageViolation

@pytest.fixture
def sample_coverage_assessment():
    return CoverageAssessment(
        assessment_id="cov_sample_123",
        tenant_id="carrier_a",
        claim_id="clm_sample_456",
        claim_version=1,
        policy_id="POL-A-HO3-001",
        policy_version="2024.1",
        verdict="covered",
        confidence=0.98,
        cited_clauses=[
            {
                "clauseId": "carrier_a:2024.1:END-WB-01:1",
                "excerpt": "We will pay up to the special sublimit of $10,000",
                "explanation": "Water backup covered via endorsement",
            },
            {
                "clauseId": "carrier_a:2024.1:SEC-I-COV-A:2",
                "excerpt": "We cover the dwelling on the residence premises",
                "explanation": "Dwelling coverage",
            },
            {
                "clauseId": "carrier_a:2024.1:SEC-I-COND:8",
                "excerpt": "Protect the property from further damage",
                "explanation": "Duty after loss",
            },
        ],
        entailment_checks=[{"verbatim_excerpt": True}],
        precedence_applied=[{"rule": "Water backup endorsement applied"}],
        abstention_reason=None,
        corpus_version="2024.1",
        model_version="rule-engine-2.0.0",
        prompt_hash="abc12345",
        retrieval_snapshot={},
    )

def test_draft_generation_limits_clauses_to_max_two(sample_coverage_assessment):
    ctx = TenantContext(tenant_id="carrier_a", actor_id="usr_a1", role="claimant")
    facts = {"peril": "water_backup", "claimed_amount": 4000.0}

    draft = ExplanationService.generate_draft(
        ctx, claim_id="clm_sample_456", claim_version=1, coverage=sample_coverage_assessment, facts=facts
    )

    # Max 2 highlighted clauses per specs/mobile.openapi.yaml
    assert len(draft.highlighted_clauses) == 2
    assert draft.highlighted_clauses[0]["clauseId"] == "carrier_a:2024.1:END-WB-01:1"
    assert draft.recommended_outcome == "approved"
    assert "water backup" in draft.summary.lower()
    assert len(draft.next_steps) >= 2
    assert draft.redaction_verified is True

def test_anti_divergence_citations_match_coverage():
    """Highlighted clauses must come strictly from the coverage assessment's cited set."""
    coverage = CoverageAssessment(
        assessment_id="cov_excl",
        tenant_id="carrier_a",
        claim_id="clm_flood",
        claim_version=1,
        policy_id="POL-A-HO3-001",
        policy_version="2024.1",
        verdict="excluded",
        confidence=0.95,
        cited_clauses=[
            {
                "clauseId": "carrier_a:2024.1:SEC-I-EXCL-WATER:6",
                "excerpt": "Flood, surface water, waves, tidal water",
                "explanation": "Flood is excluded under base policy",
            }
        ],
        entailment_checks=[{"verbatim_excerpt": True}],
        precedence_applied=[],
        abstention_reason=None,
        corpus_version="2024.1",
        model_version="rule-engine-2.0.0",
        prompt_hash="xyz789",
        retrieval_snapshot={},
    )
    ctx = TenantContext(tenant_id="carrier_a", actor_id="usr_a1", role="claimant")
    facts = {"peril": "flood"}
    draft = ExplanationService.generate_draft(ctx, "clm_flood", 1, coverage, facts)

    assert draft.recommended_outcome == "denied"
    assert len(draft.highlighted_clauses) == 1
    assert draft.highlighted_clauses[0]["clauseId"] == "carrier_a:2024.1:SEC-I-EXCL-WATER:6"

def test_fraud_redaction_guard_blocks_leakage():
    # Attempt to inject fraud score
    dirty_payload_1 = {
        "summary": "Your claim is approved.",
        "fraud_score": 0.85,
    }
    with pytest.raises(FraudLeakageViolation) as exc:
        ExplanationService.assert_user_safe_payload(dirty_payload_1)
    assert "fraud_score" in str(exc.value)

    # Attempt to inject SIU referral flag
    dirty_payload_2 = {
        "summary": "Pending SIU investigation",
        "nextSteps": [],
    }
    with pytest.raises(FraudLeakageViolation) as exc:
        ExplanationService.assert_user_safe_payload(dirty_payload_2)
    assert "siu" in str(exc.value)

    # Attempt to inject Tier 2 discrepancy code
    dirty_payload_3 = {
        "summary": "Amount mismatch detected",
        "details": {"code": "DATE_CONTRADICTION"},
    }
    with pytest.raises(FraudLeakageViolation) as exc:
        ExplanationService.assert_user_safe_payload(dirty_payload_3)
    assert "date_contradiction" in str(exc.value)
