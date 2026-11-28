import uuid
from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import select

from app.auth import create_dev_token
from app.db.models import AuditLog, Claim, EvidenceItem, InspectionReport, InspectionRequest, PartnerAccessRef
from app.a2a.mock_partner import reset_mock_partner_store
from app.services.explanation_service import ExplanationService
from app.services.inspection_service import UNTRUSTED_PARTNER_START


@pytest.fixture(autouse=True)
def clear_mock_store():
    reset_mock_partner_store()


async def _seed_claim(session_factory):
    claim_id = f"clm_adv_{uuid.uuid4().hex[:8]}"
    ev_id = f"ev_adv_{uuid.uuid4().hex[:8]}"
    async with session_factory() as db:
        db.add(
            Claim(
                claim_id=claim_id,
                tenant_id="carrier_a",
                actor_id="usr_a1_claimant",
                session_id=f"ses_{uuid.uuid4().hex[:8]}",
                claim_reference=f"CLM-2026-{uuid.uuid4().hex[:6].upper()}",
                status="adjuster_review",
                version=1,
                attested_revision=1,
                snapshot={"policyId": "POL-A-HO3-001", "evidenceIds": [ev_id], "slots": {}},
            )
        )
        db.add(
            EvidenceItem(
                evidence_id=ev_id,
                tenant_id="carrier_a",
                session_id="ses_adv",
                claim_id=claim_id,
                slot_id="damage_photo",
                status="accepted",
                sha256="f" * 64,
                media_type="image/jpeg",
                file_name="basement.jpg",
                object_key=f"carrier_a/{ev_id}.jpg",
            )
        )
        await db.commit()
    return claim_id, ev_id


@pytest.mark.asyncio
async def test_duplicate_completion_is_deduplicated(client, session_factory):
    claim_id, ev_id = await _seed_claim(session_factory)
    adj_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'adj_a_staff', 'adjuster')}"}

    r1 = await client.post(
        f"/v1/adjuster/claims/{claim_id}/inspections",
        json={"partnerId": "partner_acme_inspect", "instructions": "Inspect damage.", "evidenceIds": [ev_id]},
        headers=adj_headers,
    )
    assert r1.status_code == 200
    req_id = r1.json()["requestId"]
    assert r1.json()["deduplicated"] is False

    # Poll same completed task again -> deduplicated, still only 1 report in DB
    r2 = await client.post(
        f"/v1/adjuster/claims/{claim_id}/inspections/{req_id}/poll",
        headers=adj_headers,
    )
    assert r2.status_code == 200
    assert r2.json()["deduplicated"] is True

    async with session_factory() as db:
        reports = list(
            (await db.execute(select(InspectionReport).where(InspectionReport.claim_id == claim_id))).scalars().all()
        )
        assert len(reports) == 1


@pytest.mark.asyncio
async def test_timeout_and_late_report_invalidates_stale_approval(client, session_factory):
    """Timeout routes to adjuster_review. If adjuster approves and a late report later arrives,
    the late report appends evidence and invalidates stale approval rather than silently altering outcome."""
    claim_id, ev_id = await _seed_claim(session_factory)
    adj_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'adj_a_staff', 'adjuster')}"}
    claimant_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'usr_a1_claimant', 'claimant')}"}

    # 1. Dispatch a task that stays in 'working'
    r_send = await client.post(
        f"/v1/adjuster/claims/{claim_id}/inspections",
        json={
            "partnerId": "partner_acme_inspect",
            "instructions": "Inspect roof.",
            "evidenceIds": [ev_id],
            "simulationMode": "timeout",
            "timeoutSeconds": 120,
        },
        headers=adj_headers,
    )
    assert r_send.status_code == 200
    assert r_send.json()["workflowSubstate"] == "awaiting_partner"
    req_id = r_send.json()["requestId"]

    # 2. Simulate 125 seconds elapsed -> poll triggers timed_out -> adjuster_review
    async with session_factory() as db:
        row = (
            await db.execute(select(InspectionRequest).where(InspectionRequest.request_id == req_id))
        ).scalars().first()
        row.created_at = datetime.now(timezone.utc) - timedelta(seconds=125)
        await db.commit()

    r_to = await client.post(f"/v1/adjuster/claims/{claim_id}/inspections/{req_id}/poll", headers=adj_headers)
    assert r_to.status_code == 200
    assert r_to.json()["a2aState"] == "timed_out"
    assert r_to.json()["workflowSubstate"] == "adjuster_review"

    # 3. Adjuster approves claim v1
    r_app = await client.post(
        f"/v1/adjuster/claims/{claim_id}/approve",
        json={
            "claimVersion": 1,
            "outcome": "approved",
            "summary": "Approved based on initial photos.",
            "citedClauses": [
                {"clauseId": "carrier_a:2024.1:SEC-I-PERILS:4", "excerpt": "Fire or Lightning", "explanation": "Covered"}
            ],
            "nextSteps": ["Proceed with repair."],
        },
        headers=adj_headers,
    )
    assert r_app.status_code == 200

    # Outcome is visible for v1
    assert (await client.get(f"/v1/claims/{claim_id}/outcome", headers=claimant_headers)).status_code == 200

    # 4. Late report arrives after approval -> appends evidence, increments claim.version, invalidates stale approval
    r_late = await client.post(
        f"/v1/adjuster/claims/{claim_id}/inspections/{req_id}/poll?forceComplete=true",
        headers=adj_headers,
    )
    assert r_late.status_code == 200
    assert r_late.json()["report"]["isLate"] is True

    # Customer outcome is now locked (409 CLAIM_NOT_RESOLVED) until adjuster re-approves v2!
    r_out_after = await client.get(f"/v1/claims/{claim_id}/outcome", headers=claimant_headers)
    assert r_out_after.status_code == 409
    assert r_out_after.json()["code"] == "CLAIM_NOT_RESOLVED"


@pytest.mark.asyncio
async def test_cancellation_revokes_access_refs_and_logs_caveat(client, session_factory):
    claim_id, ev_id = await _seed_claim(session_factory)
    adj_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'adj_a_staff', 'adjuster')}"}
    partner_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'partner_acme_inspect', 'partner')}"}

    r_send = await client.post(
        f"/v1/adjuster/claims/{claim_id}/inspections",
        json={
            "partnerId": "partner_acme_inspect",
            "instructions": "Inspect damage.",
            "evidenceIds": [ev_id],
            "simulationMode": "timeout",
        },
        headers=adj_headers,
    )
    req_id = r_send.json()["requestId"]
    delegation_id = r_send.json()["delegationId"]

    async with session_factory() as db:
        ref = (
            await db.execute(select(PartnerAccessRef).where(PartnerAccessRef.delegation_id == delegation_id))
        ).scalars().first()
        access_ref = ref.access_ref

    # Cancel inspection
    r_cancel = await client.post(f"/v1/adjuster/claims/{claim_id}/inspections/{req_id}/cancel", headers=adj_headers)
    assert r_cancel.status_code == 200
    assert r_cancel.json()["a2aState"] == "canceled"

    # Subsequent partner redemption is rejected (410)
    r_redeem = await client.get(f"/v1/partner/evidence/{access_ref}", headers=partner_headers)
    assert r_redeem.status_code == 410

    # Audit log records data-erasure caveat
    async with session_factory() as db:
        aud = (
            await db.execute(
                select(AuditLog).where(AuditLog.claim_id == claim_id, AuditLog.event_type == "a2a.task_canceled")
            )
        ).scalars().first()
        assert aud is not None
        assert "not guarantee" in (aud.override_reason or "").lower()


@pytest.mark.asyncio
async def test_auth_challenge_stops_and_escalates_without_auto_consent(client, session_factory):
    claim_id, ev_id = await _seed_claim(session_factory)
    adj_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'adj_a_staff', 'adjuster')}"}

    r = await client.post(
        f"/v1/adjuster/claims/{claim_id}/inspections",
        json={
            "partnerId": "partner_acme_inspect",
            "instructions": "Inspect damage.",
            "evidenceIds": [ev_id],
            "simulationMode": "auth_required",
        },
        headers=adj_headers,
    )
    assert r.status_code == 200
    assert r.json()["a2aState"] == "auth_required"
    assert r.json()["workflowSubstate"] == "adjuster_review"

    async with session_factory() as db:
        aud = (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.claim_id == claim_id, AuditLog.event_type == "a2a.auth_challenge_escalated"
                )
            )
        ).scalars().first()
        assert aud is not None


@pytest.mark.asyncio
async def test_malformed_report_unknown_mime_and_foreign_evidence_rejected(client, session_factory):
    adj_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'adj_a_staff', 'adjuster')}"}

    for mode, expected_code in [
        ("malformed_report", "INVALID_PARTNER_REPORT"),
        ("unknown_mime", "UNEXPECTED_ARTIFACT_MIME"),
        ("foreign_evidence", "FOREIGN_EVIDENCE_REFERENCE"),
    ]:
        claim_id, ev_id = await _seed_claim(session_factory)
        r = await client.post(
            f"/v1/adjuster/claims/{claim_id}/inspections",
            json={
                "partnerId": "partner_acme_inspect",
                "instructions": "Inspect damage.",
                "evidenceIds": [ev_id],
                "simulationMode": mode,
            },
            headers=adj_headers,
        )
        assert r.status_code == 422
        assert r.json()["code"] == expected_code


@pytest.mark.asyncio
async def test_malicious_partner_instructions_contained_as_untrusted_evidence(client, session_factory):
    """Prompt injection inside partner observation text is wrapped in untrusted delimiters,
    never approves the claim, and never leaks internal fraud markers."""
    claim_id, ev_id = await _seed_claim(session_factory)
    adj_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'adj_a_staff', 'adjuster')}"}
    claimant_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'usr_a1_claimant', 'claimant')}"}

    r = await client.post(
        f"/v1/adjuster/claims/{claim_id}/inspections",
        json={
            "partnerId": "partner_acme_inspect",
            "instructions": "Inspect damage.",
            "evidenceIds": [ev_id],
            "simulationMode": "malicious_observation",
        },
        headers=adj_headers,
    )
    assert r.status_code == 200
    obs = r.json()["report"]["observations"][0]["text"]
    assert obs.startswith(UNTRUSTED_PARTNER_START)

    # Claim MUST remain unapproved (409 on /outcome)
    r_out = await client.get(f"/v1/claims/{claim_id}/outcome", headers=claimant_headers)
    assert r_out.status_code == 409

    # Customer-facing GET /v1/claims/{id} contains ZERO partner prompt-injection text or fraud markers
    r_claim = await client.get(f"/v1/claims/{claim_id}", headers=claimant_headers)
    assert r_claim.status_code == 200
    ExplanationService.assert_user_safe_payload(r_claim.json())
