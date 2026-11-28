import time
import uuid
import pytest
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import select

from app.auth import TenantContext, create_dev_token
from app.db.models import Claim, Policy, CoverageAssessment, FraudAssessment, ClaimAnalysisDraft, WorkflowCheckpoint, AuditLog
from app.services.corpus_service import CorpusService
from app.workflow.state import ClaimWorkflowState
from app.workflow.pipeline import ClaimAssessmentPipeline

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
async def test_pipeline_e2e_execution(session_factory):
    claim_id = f"clm_e2e_{uuid.uuid4().hex[:8]}"
    run_id = f"run_{uuid.uuid4().hex[:8]}"

    async with session_factory() as db:
        # Seed claim
        claim = Claim(
            claim_id=claim_id,
            tenant_id="carrier_a",
            actor_id="usr_a1_claimant",
            session_id=f"ses_{uuid.uuid4().hex[:8]}",
            claim_reference="CLM-2026-WB001",
            status="processing",
            version=1,
            attested_revision=1,
            snapshot={
                "policyId": "POL-A-HO3-001",
                "evidenceIds": ["ev_photo_1", "ev_receipt_1"],
                "slots": {
                    "peril": "water_backup",
                    "lossDate": "2024-05-15T00:00:00Z",
                    "lossDescription": "Basement drain overflowed after thunderstorm, damaging carpet and drywall",
                    "claimedAmount": 4200.0,
                    "emergency": False,
                    "propertyAddress": "123 Elm Street, Apex City",
                    "contractorName": "Apex Water Mitigation",
                },
            },
        )
        db.add(claim)
        await db.commit()

        # Run Pipeline
        t0 = time.time()
        pipeline = ClaimAssessmentPipeline(db)
        initial_state = ClaimWorkflowState(
            tenant_id="carrier_a",
            actor_id="usr_a1_claimant",
            claim_id=claim_id,
            claim_version=1,
            run_id=run_id,
        )

        final_state = await pipeline.run(initial_state)
        elapsed = time.time() - t0

        # Assertions
        assert elapsed < 5.0  # Well within p95 <= 30s
        assert final_state.triage_route == "adjuster_review"
        assert final_state.coverage_assessment["verdict"] == "covered"
        assert final_state.fraud_assessment["riskBand"] in ["low", "moderate"]
        assert final_state.customer_draft["recommendedOutcome"] == "approved"
        assert len(final_state.customer_draft["highlightedClauses"]) <= 2

        # Checkpoints verification
        chk_res = await db.execute(
            select(WorkflowCheckpoint).where(
                WorkflowCheckpoint.tenant_id == "carrier_a",
                WorkflowCheckpoint.run_id == run_id,
            )
        )
        checkpoints = list(chk_res.scalars().all())
        assert len(checkpoints) >= 6

        # Audit log verification
        audit_res = await db.execute(
            select(AuditLog).where(
                AuditLog.tenant_id == "carrier_a",
                AuditLog.claim_id == claim_id,
                AuditLog.event_type == "claim.analysis_completed",
            )
        )
        audit = audit_res.scalars().first()
        assert audit is not None
        assert audit.versions.get("corpus_version") == "2024.1"

@pytest.mark.asyncio
async def test_adjuster_analysis_endpoint_and_isolation(client, session_factory):
    claim_id = f"clm_adj_{uuid.uuid4().hex[:8]}"
    run_id = f"run_{uuid.uuid4().hex[:8]}"

    async with session_factory() as db:
        claim = Claim(
            claim_id=claim_id,
            tenant_id="carrier_a",
            actor_id="usr_a1_claimant",
            session_id=f"ses_{uuid.uuid4().hex[:8]}",
            claim_reference="CLM-2026-FIRE01",
            status="processing",
            version=1,
            attested_revision=1,
            snapshot={
                "policyId": "POL-A-HO3-001",
                "evidenceIds": ["ev_fire_1"],
                "slots": {
                    "peril": "fire",
                    "lossDate": "2024-05-10T00:00:00Z",
                    "lossDescription": "Kitchen grease fire scorched cabinets and ceiling",
                    "claimedAmount": 12000.0,
                },
            },
        )
        db.add(claim)
        await db.commit()

        pipeline = ClaimAssessmentPipeline(db)
        await pipeline.run(
            ClaimWorkflowState(
                tenant_id="carrier_a",
                actor_id="usr_a1_claimant",
                claim_id=claim_id,
                claim_version=1,
                run_id=run_id,
            )
        )

    # 1. Carrier A Adjuster -> 200 OK with full package
    adj_token_a = create_dev_token("carrier_a", "adj_a_staff", "adjuster")
    resp_adj_a = await client.get(
        f"/v1/adjuster/claims/{claim_id}/analysis",
        headers={"Authorization": f"Bearer {adj_token_a}"},
    )
    assert resp_adj_a.status_code == 200
    data = resp_adj_a.json()
    assert data["claimId"] == claim_id
    assert data["coverageAssessment"]["verdict"] == "covered"
    assert "fraudAssessment" in data
    assert "customerDraft" in data

    # 2. Claimant token -> 403 Forbidden
    claimant_token_a = create_dev_token("carrier_a", "usr_a1_claimant", "claimant")
    resp_claimant = await client.get(
        f"/v1/adjuster/claims/{claim_id}/analysis",
        headers={"Authorization": f"Bearer {claimant_token_a}"},
    )
    assert resp_claimant.status_code == 403

    # 3. Carrier B Adjuster -> 404 Not Found (Cross-tenant boundary!)
    adj_token_b = create_dev_token("carrier_b", "adj_b_staff", "adjuster")
    resp_adj_b = await client.get(
        f"/v1/adjuster/claims/{claim_id}/analysis",
        headers={"Authorization": f"Bearer {adj_token_b}"},
    )
    assert resp_adj_b.status_code == 404
    assert resp_adj_b.json()["code"] == "CLAIM_NOT_FOUND"

@pytest.mark.asyncio
async def test_pipeline_fallback_on_unrecoverable_error(session_factory):
    """If an unrecoverable failure occurs, human_fallback executes without crashing."""
    claim_id = f"clm_err_{uuid.uuid4().hex[:8]}"

    async with session_factory() as db:
        claim = Claim(
            claim_id=claim_id,
            tenant_id="carrier_a",
            actor_id="usr_a1_claimant",
            session_id=f"ses_{uuid.uuid4().hex[:8]}",
            claim_reference="CLM-2026-ERR01",
            status="processing",
            version=1,
            attested_revision=1,
            snapshot={
                "policyId": "POL-NONEXISTENT",  # Invalid policy forces error
                "evidenceIds": [],
                "slots": {},
            },
        )
        db.add(claim)
        await db.commit()

        pipeline = ClaimAssessmentPipeline(db)
        state = await pipeline.run(
            ClaimWorkflowState(
                tenant_id="carrier_a",
                actor_id="usr_a1_claimant",
                claim_id=claim_id,
                claim_version=1,
                run_id=f"run_err_{uuid.uuid4().hex[:8]}",
            )
        )

        assert state.triage_route == "human_fallback"

        # Claim was set to adjuster_review
        updated_claim = (
            await db.execute(select(Claim).where(Claim.claim_id == claim_id))
        ).scalars().first()
        assert updated_claim.status == "adjuster_review"

        # Fallback recorded in audit log
        audit = (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.claim_id == claim_id,
                    AuditLog.event_type == "claim.analysis_fallback",
                )
            )
        ).scalars().first()
        assert audit is not None
        assert "AGENT_ERROR" in audit.override_reason
