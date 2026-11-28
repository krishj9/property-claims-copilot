import pytest
from datetime import datetime, timezone
from pathlib import Path

from app.auth import TenantContext, ProblemException
from app.services.corpus_service import CorpusService
from app.services.retrieval_service import RetrievalService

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
async def test_carrier_a_water_backup_retrieval(session_factory):
    ctx = TenantContext(tenant_id="carrier_a", actor_id="usr_a1", role="claimant")
    async with session_factory() as db:
        # Resolve governing policy
        policy = await RetrievalService.resolve_governing_policy(
            db, ctx, policy_id="POL-A-HO3-001", loss_date=datetime(2024, 5, 10, tzinfo=timezone.utc)
        )
        assert policy.policy_id == "POL-A-HO3-001"

        # Search for water backup
        clauses, snapshot = await RetrievalService.search_clauses(
            db=db,
            ctx=ctx,
            policy_id="POL-A-HO3-001",
            policy_version="2024.1",
            query="water backup through sewers or drains in basement",
            limit=5,
        )
        assert len(clauses) > 0
        clause_ids = [c["clauseId"] for c in clauses]

        # Carrier A has the Water Backup endorsement attached!
        assert "carrier_a:2024.1:END-WB-01:1" in clause_ids
        wb_clause = next(c for c in clauses if c["clauseId"] == "carrier_a:2024.1:END-WB-01:1")
        assert wb_clause["docType"] == "endorsement"
        assert "carrier_a:2024.1:SEC-I-EXCL-WATER:6" in wb_clause["overridesClauseIds"]

        # Base exclusion is also retrieved so downstream engine can resolve precedence
        assert "carrier_a:2024.1:SEC-I-EXCL-WATER:6" in clause_ids

        # Verify specs/mcp-tools.json projection contract
        assert "clauseId" in wb_clause
        assert "documentVersion" in wb_clause
        assert "page" in wb_clause
        assert "text" in wb_clause

@pytest.mark.asyncio
async def test_carrier_b_water_damage_has_no_endorsement(session_factory):
    ctx = TenantContext(tenant_id="carrier_b", actor_id="usr_b1", role="claimant")
    async with session_factory() as db:
        clauses, snapshot = await RetrievalService.search_clauses(
            db=db,
            ctx=ctx,
            policy_id="POL-B-HO3-002",
            policy_version="2024.2",
            query="sewer backup drain water damage",
            limit=5,
        )
        assert len(clauses) > 0
        clause_ids = [c["clauseId"] for c in clauses]

        # Carrier B has Water Damage exclusion, but NO water backup endorsement
        assert "carrier_b:2024.2:SEC-I-EXCL-WATER:5" in clause_ids
        for c in clauses:
            assert "END-WB" not in c["clauseId"]

@pytest.mark.asyncio
async def test_cross_tenant_isolation_retrieval(session_factory):
    """Carrier A authenticated user CANNOT retrieve Carrier B clauses."""
    ctx_a = TenantContext(tenant_id="carrier_a", actor_id="usr_a1", role="claimant")
    async with session_factory() as db:
        # Carrier A attempting to search Carrier B policy returns empty or fails policy resolution
        clauses, snapshot = await RetrievalService.search_clauses(
            db=db,
            ctx=ctx_a,
            policy_id="POL-B-HO3-002",
            policy_version="2024.2",
            query="roof surface actual cash value windstorm",
        )
        assert len(clauses) == 0
        assert snapshot["totalCandidates"] == 0

        # Attempting to resolve Carrier B policy under Carrier A tenant raises 404
        with pytest.raises(ProblemException) as exc:
            await RetrievalService.resolve_governing_policy(db, ctx_a, policy_id="POL-B-HO3-002")
        assert exc.value.status == 404
        assert exc.value.code == "POLICY_NOT_FOUND"

@pytest.mark.asyncio
async def test_policy_effective_window_validation(session_factory):
    ctx_a = TenantContext(tenant_id="carrier_a", actor_id="usr_a1", role="claimant")
    async with session_factory() as db:
        # Loss date within term (2024-05-01): OK
        policy = await RetrievalService.resolve_governing_policy(
            db, ctx_a, "POL-A-HO3-001", loss_date=datetime(2024, 5, 1, tzinfo=timezone.utc)
        )
        assert policy.policy_id == "POL-A-HO3-001"

        # Loss date after expiration (2026-06-01): 422 POLICY_OUT_OF_EFFECTIVE_WINDOW
        with pytest.raises(ProblemException) as exc:
            await RetrievalService.resolve_governing_policy(
                db, ctx_a, "POL-A-HO3-001", loss_date=datetime(2026, 6, 1, tzinfo=timezone.utc)
            )
        assert exc.value.status == 422
        assert exc.value.code == "POLICY_OUT_OF_EFFECTIVE_WINDOW"

@pytest.mark.asyncio
async def test_similarity_floor_abstention(session_factory):
    """Gibberish queries return zero clauses when all similarity falls below floor."""
    ctx_a = TenantContext(tenant_id="carrier_a", actor_id="usr_a1", role="claimant")
    async with session_factory() as db:
        clauses, snapshot = await RetrievalService.search_clauses(
            db=db,
            ctx=ctx_a,
            policy_id="POL-A-HO3-001",
            policy_version="2024.1",
            query="quantum entanglement relativistic gravitational tachyon warp drive",
            similarity_floor=0.45,
        )
        assert len(clauses) == 0
        assert snapshot["topKClauseIds"] == []
