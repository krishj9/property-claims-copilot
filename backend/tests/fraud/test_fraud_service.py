import pytest
from datetime import datetime, timezone
from pathlib import Path

from app.auth import TenantContext
from app.db.models import Claim, Policy
from app.services.corpus_service import CorpusService
from app.services.retrieval_service import RetrievalService
from app.services.fraud.discrepancy_engine import DiscrepancyEngine
from app.services.fraud.entity_matcher import EntityMatcher
from app.services.fraud.fraud_service import FraudService

@pytest.fixture(autouse=True)
async def seed_corpora(session_factory):
    base_dir = Path(__file__).resolve().parents[3]
    corpus_a = base_dir / "fixtures" / "policies" / "carrier_a"
    corpus_b = base_dir / "fixtures" / "policies" / "carrier_b"

    async with session_factory() as db:
        await CorpusService.ingest_carrier_corpus(
            db=db, tenant_id="carrier_a", corpus_dir=str(corpus_a), corpus_version="2024.1"
        )
        await CorpusService.ingest_carrier_corpus(
            db=db, tenant_id="carrier_b", corpus_dir=str(corpus_b), corpus_version="2024.2"
        )

def test_tier2_date_contradiction():
    facts = {
        "loss_date": "2024-05-15T00:00:00Z",
        "loss_description": "Water pipe leak happened months ago back in 2021",
        "claimed_amount": 2500.0,
    }
    policy_limits = {
        "dwelling": 350000.0,
        "effective_from": "2024-01-01T00:00:00Z",
        "effective_to": "2025-01-01T00:00:00Z",
    }
    signals = DiscrepancyEngine.evaluate_rules(facts, policy_limits, evidence_ids=["ev_1"])
    codes = [s["code"] for s in signals]
    assert "DATE_CONTRADICTION" in codes
    date_sig = next(s for s in signals if s["code"] == "DATE_CONTRADICTION")
    assert len(date_sig["benignAlternatives"]) >= 2
    assert date_sig["evidenceIds"] == ["ev_1"]

def test_tier2_amount_mismatch():
    facts = {
        "loss_date": "2024-05-15T00:00:00Z",
        "loss_description": "Windstorm roof damage",
        "claimed_amount": 600000.0,  # Exceeds $350k dwelling limit by > 25%
        "peril": "wind_hail",
    }
    policy_limits = {
        "dwelling": 350000.0,
        "effective_from": "2024-01-01T00:00:00Z",
        "effective_to": "2025-01-01T00:00:00Z",
    }
    signals = DiscrepancyEngine.evaluate_rules(facts, policy_limits, evidence_ids=["ev_1", "ev_2"])
    codes = [s["code"] for s in signals]
    assert "AMOUNT_MISMATCH" in codes

@pytest.mark.asyncio
async def test_tier3_entity_matcher_within_tenant_and_cross_tenant_isolation(session_factory):
    ctx_a = TenantContext(tenant_id="carrier_a", actor_id="usr_a1", role="claimant")
    ctx_b = TenantContext(tenant_id="carrier_b", actor_id="usr_b1", role="claimant")

    async with session_factory() as db:
        # Seed prior claims
        claim_a1 = Claim(
            claim_id="clm_prior_a1",
            tenant_id="carrier_a",
            actor_id="usr_a_old",
            session_id="ses_prior_a1",
            claim_reference="CLM-2024-0001",
            status="resolved",
            version=1,
            attested_revision=1,
            snapshot={
                "slots": {
                    "property_address": "742 Evergreen Terrace, Springfield",
                    "contractor_name": "Apex Restoration Specialists",
                }
            },
        )
        claim_b1 = Claim(
            claim_id="clm_prior_b1",
            tenant_id="carrier_b",
            actor_id="usr_b_old",
            session_id="ses_prior_b1",
            claim_reference="CLM-2024-0002",
            status="resolved",
            version=1,
            attested_revision=1,
            snapshot={
                "slots": {
                    "property_address": "742 Evergreen Terrace, Springfield",  # Same address, different carrier!
                }
            },
        )
        db.add_all([claim_a1, claim_b1])
        await db.commit()

        # Current claim in Carrier A with matching address
        facts = {
            "property_address": "742 Evergreen Terrace, Springfield",
            "contractor_name": "Apex Restoration Specialists",
        }
        matches_a = await EntityMatcher.match_entities(db, ctx_a, "clm_new_a", facts)
        assert len(matches_a) >= 1
        matched_ids = [m["matchedClaimId"] for m in matches_a]
        assert "clm_prior_a1" in matched_ids
        # Carrier B claim must NOT be matched!
        assert "clm_prior_b1" not in matched_ids
        assert matches_a[0]["requiresHumanReview"] is True

        # Current claim in Carrier B with same address
        matches_b = await EntityMatcher.match_entities(db, ctx_b, "clm_new_b", facts)
        matched_ids_b = [m["matchedClaimId"] for m in matches_b]
        assert "clm_prior_b1" in matched_ids_b
        assert "clm_prior_a1" not in matched_ids_b

@pytest.mark.asyncio
async def test_unified_fraud_screening_and_mcp_projection(session_factory):
    ctx_a = TenantContext(tenant_id="carrier_a", actor_id="usr_a1", role="claimant")
    async with session_factory() as db:
        policy = await RetrievalService.resolve_governing_policy(db, ctx_a, "POL-A-HO3-001")
        facts = {
            "peril": "theft",
            "loss_description": "Electronics and jewelry stolen from master bedroom",
            "claimed_amount": 8500.0,
            "days_since_inception": 20, # Early claim
            "prior_claims": 2,          # Repeated claims
            "reporting_delay": 15,
        }

        assessment = await FraudService.screen_claim(
            db=db,
            ctx=ctx_a,
            claim_id="clm_fraud_screen_test",
            claim_version=1,
            facts=facts,
            governing_policy=policy,
            evidence_ids=["ev_photo_1", "ev_receipt_1"],
        )

        assert assessment.assessment_id.startswith("frd_")
        assert assessment.tenant_id == "carrier_a"
        assert 0.0 <= assessment.calibrated_probability <= 1.0
        assert assessment.risk_band in ["low", "moderate", "elevated"]
        assert len(assessment.limitations) >= 2

        # Verify specs/mcp-tools.json screen_claim_fraud output schema projection
        mcp_proj = FraudService.project_mcp_output(assessment)
        assert "assessmentId" in mcp_proj
        assert "claimId" in mcp_proj
        assert "version" in mcp_proj
        assert "signals" in mcp_proj
        assert "limitations" in mcp_proj
