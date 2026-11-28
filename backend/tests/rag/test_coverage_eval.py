import pytest
from datetime import datetime, timezone
from pathlib import Path

from app.auth import TenantContext
from app.services.corpus_service import CorpusService
from app.services.retrieval_service import RetrievalService
from app.services.coverage_service import CoverageService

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

@pytest.mark.asyncio
async def test_carrier_a_water_backup_endorsement_covered(session_factory):
    """Carrier A: water backup under $10k sublimit is covered via endorsement override."""
    ctx = TenantContext(tenant_id="carrier_a", actor_id="usr_a1", role="claimant")
    async with session_factory() as db:
        policy = await RetrievalService.resolve_governing_policy(db, ctx, "POL-A-HO3-001")
        clauses, snapshot = await RetrievalService.search_clauses(
            db, ctx, "POL-A-HO3-001", "2024.1", "water backup sewer drain sump overflow"
        )

        facts = {
            "peril": "water_backup",
            "loss_description": "Sewage and water backed up through basement drain during heavy rain",
            "claimed_amount": 4500.0,
            "loss_date": "2024-05-15T00:00:00Z",
        }

        assessment = await CoverageService.evaluate_coverage(
            db=db,
            ctx=ctx,
            claim_id="clm_test_wb_cov",
            claim_version=1,
            extracted_facts=facts,
            governing_policy=policy,
            retrieved_clauses=clauses,
            retrieval_snapshot=snapshot,
        )

        assert assessment.verdict == "covered"
        assert len(assessment.precedence_applied) == 1
        assert len(assessment.cited_clauses) == 1
        assert "carrier_a:2024.1:END-WB-01:1" in assessment.cited_clauses[0]["clauseId"]
        # Entailment check passed
        assert len(assessment.entailment_checks) == 1
        assert assessment.entailment_checks[0]["verbatim_excerpt"] is True

@pytest.mark.asyncio
async def test_carrier_a_water_backup_exceeds_sublimit_partially_covered(session_factory):
    """Carrier A: water backup exceeding $10k is partially covered (capped at sublimit)."""
    ctx = TenantContext(tenant_id="carrier_a", actor_id="usr_a1", role="claimant")
    async with session_factory() as db:
        policy = await RetrievalService.resolve_governing_policy(db, ctx, "POL-A-HO3-001")
        clauses, snapshot = await RetrievalService.search_clauses(
            db, ctx, "POL-A-HO3-001", "2024.1", "water backup sewer drain overflow"
        )

        facts = {
            "peril": "water_backup",
            "loss_description": "Extensive sewer backup destroyed finished basement and furnace",
            "claimed_amount": 16500.0,
            "loss_date": "2024-05-15T00:00:00Z",
        }

        assessment = await CoverageService.evaluate_coverage(
            db=db,
            ctx=ctx,
            claim_id="clm_test_wb_partial",
            claim_version=1,
            extracted_facts=facts,
            governing_policy=policy,
            retrieved_clauses=clauses,
            retrieval_snapshot=snapshot,
        )

        assert assessment.verdict == "partially_covered"
        assert "carrier_a:2024.1:END-WB-01:1" in assessment.cited_clauses[0]["clauseId"]
        assert assessment.entailment_checks[0]["verbatim_excerpt"] is True

@pytest.mark.asyncio
async def test_carrier_b_water_backup_excluded(session_factory):
    """Carrier B: water backup is excluded because Carrier B has no water backup endorsement."""
    ctx = TenantContext(tenant_id="carrier_b", actor_id="usr_b1", role="claimant")
    async with session_factory() as db:
        policy = await RetrievalService.resolve_governing_policy(db, ctx, "POL-B-HO3-002")
        clauses, snapshot = await RetrievalService.search_clauses(
            db, ctx, "POL-B-HO3-002", "2024.2", "sewer backup water drain overflow"
        )

        facts = {
            "peril": "water_backup",
            "loss_description": "Water backup from city drain into basement",
            "claimed_amount": 3000.0,
            "loss_date": "2024-08-01T00:00:00Z",
        }

        assessment = await CoverageService.evaluate_coverage(
            db=db,
            ctx=ctx,
            claim_id="clm_test_cb_wb_excl",
            claim_version=1,
            extracted_facts=facts,
            governing_policy=policy,
            retrieved_clauses=clauses,
            retrieval_snapshot=snapshot,
        )

        assert assessment.verdict == "excluded"
        assert len(assessment.precedence_applied) == 0
        assert "SEC-I-EXCL-WATER" in assessment.cited_clauses[0]["clauseId"]

@pytest.mark.asyncio
async def test_carrier_a_flood_is_excluded(session_factory):
    """Flood is excluded under base policy and NOT covered by water backup endorsement."""
    ctx = TenantContext(tenant_id="carrier_a", actor_id="usr_a1", role="claimant")
    async with session_factory() as db:
        policy = await RetrievalService.resolve_governing_policy(db, ctx, "POL-A-HO3-001")
        clauses, snapshot = await RetrievalService.search_clauses(
            db, ctx, "POL-A-HO3-001", "2024.1", "river overflow flood storm surge"
        )

        facts = {
            "peril": "flood",
            "loss_description": "Nearby river crested and flooded the first floor with 3 feet of water",
            "claimed_amount": 50000.0,
            "loss_date": "2024-05-01T00:00:00Z",
        }

        assessment = await CoverageService.evaluate_coverage(
            db=db,
            ctx=ctx,
            claim_id="clm_test_flood_excl",
            claim_version=1,
            extracted_facts=facts,
            governing_policy=policy,
            retrieved_clauses=clauses,
            retrieval_snapshot=snapshot,
        )

        assert assessment.verdict == "excluded"
        assert "EXCL-WATER" in assessment.cited_clauses[0]["clauseId"]

@pytest.mark.asyncio
async def test_other_structures_is_category_not_peril(session_factory):
    """Submitting 'other_structures' as peril forces contested/abstention per §1 & §7."""
    ctx = TenantContext(tenant_id="carrier_a", actor_id="usr_a1", role="claimant")
    async with session_factory() as db:
        policy = await RetrievalService.resolve_governing_policy(db, ctx, "POL-A-HO3-001")
        clauses, snapshot = await RetrievalService.search_clauses(
            db, ctx, "POL-A-HO3-001", "2024.1", "other structures detached garage"
        )

        facts = {
            "peril": "other_structures",
            "loss_description": "Detached shed damaged",
            "claimed_amount": 2000.0,
            "loss_date": "2024-05-01T00:00:00Z",
        }

        assessment = await CoverageService.evaluate_coverage(
            db=db,
            ctx=ctx,
            claim_id="clm_test_cov_b_peril_abstain",
            claim_version=1,
            extracted_facts=facts,
            governing_policy=policy,
            retrieved_clauses=clauses,
            retrieval_snapshot=snapshot,
        )

        assert assessment.verdict == "contested"
        assert assessment.abstention_reason == "COVERAGE_CATEGORY_IS_NOT_AN_INSURED_PERIL"

@pytest.mark.asyncio
async def test_entailment_failure_downgrades_to_insufficient_evidence(session_factory):
    """If an assertion cites a non-verbatim excerpt or hallucinated clause, entailment fails."""
    fake_retrieved = [{
        "clauseId": "carrier_a:2024.1:SEC-I-PERILS:4",
        "text": "We insure against direct physical loss caused by Fire or Lightning.",
        "heading": "Perils",
        "docType": "base",
    }]
    # Attempting to cite a fabricated excerpt
    bad_citation = [{
        "clauseId": "carrier_a:2024.1:SEC-I-PERILS:4",
        "excerpt": "We pay all claims unconditionally without question.",
        "explanation": "Fake assertion",
    }]
    passed, checks = CoverageService.verify_entailment(bad_citation, fake_retrieved)
    assert passed is False
    assert checks[0]["verbatim_excerpt"] is False
