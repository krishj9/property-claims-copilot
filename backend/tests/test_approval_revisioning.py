import json
import uuid
from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import select

from app.db.models import AuditLog, IdempotencyKey
from app.services.explanation_service import ExplanationService
from app.services.idempotency_service import IdempotencyService
from tests.helpers import JPEG, key, ready_session, sha, submit


@pytest.mark.asyncio
async def test_material_new_evidence_invalidates_approval_and_requires_reapproval(
    client, auth_headers_carrier_a_claimant, auth_headers_carrier_a_adjuster
):
    # 1. Submit a claim
    session_id, revision, ev_id = await ready_session(client, auth_headers_carrier_a_claimant)
    sub = await submit(client, auth_headers_carrier_a_claimant, session_id, revision, [ev_id])
    assert sub.status_code == 201
    claim_id = sub.json()["claimId"]

    # 2. Adjuster approves v1
    app1 = await client.post(
        f"/v1/adjuster/claims/{claim_id}/approve",
        json={
            "claimVersion": 1,
            "outcome": "approved",
            "summary": "Initial approval for v1.",
            "citedClauses": [
                {"clauseId": "carrier_a:2024.1:SEC-I-PERILS:4", "excerpt": "Fire", "explanation": "Covered"}
            ],
            "nextSteps": ["Proceed with repair."],
        },
        headers=auth_headers_carrier_a_adjuster,
    )
    assert app1.status_code == 200
    assert (await client.get(f"/v1/claims/{claim_id}/outcome", headers=auth_headers_carrier_a_claimant)).status_code == 200

    # 3. Claimant uploads material new evidence -> bumps claim.version to 2 & invalidates stale approval
    new_jpg = JPEG + b"supplemental-contractor-invoice"
    up = await client.post(
        f"/v1/claims/{claim_id}/evidence",
        files={"file": ("supplement.jpg", new_jpg, "image/jpeg")},
        data={"metadata": json.dumps({"slotId": "additional_photo", "sha256": sha(new_jpg), "source": "files"})},
        headers={**auth_headers_carrier_a_claimant, "Idempotency-Key": key("ev")},
    )
    assert up.status_code == 201
    assert up.json()["status"] == "accepted"

    # Outcome is immediately locked (409 CLAIM_NOT_RESOLVED)
    locked = await client.get(f"/v1/claims/{claim_id}/outcome", headers=auth_headers_carrier_a_claimant)
    assert locked.status_code == 409
    assert locked.json()["code"] == "CLAIM_NOT_RESOLVED"

    # 4. Adjuster re-approves v2 -> outcome unlocked again
    app2 = await client.post(
        f"/v1/adjuster/claims/{claim_id}/approve",
        json={
            "claimVersion": 2,
            "outcome": "partially_approved",
            "summary": "Re-approved after reviewing supplemental evidence.",
            "citedClauses": [
                {"clauseId": "carrier_a:2024.1:SEC-I-PERILS:4", "excerpt": "Fire", "explanation": "Covered"}
            ],
            "nextSteps": ["Review updated estimate."],
        },
        headers=auth_headers_carrier_a_adjuster,
    )
    assert app2.status_code == 200

    out2 = await client.get(f"/v1/claims/{claim_id}/outcome", headers=auth_headers_carrier_a_claimant)
    assert out2.status_code == 200
    assert out2.json()["outcome"] == "partially_approved"


@pytest.mark.asyncio
async def test_adjuster_override_and_separate_siu_referral_without_customer_leakage(
    client, session_factory, auth_headers_carrier_a_claimant, auth_headers_carrier_a_adjuster
):
    session_id, revision, ev_id = await ready_session(client, auth_headers_carrier_a_claimant)
    sub = await submit(client, auth_headers_carrier_a_claimant, session_id, revision, [ev_id])
    claim_id = sub.json()["claimId"]

    # Separate authorized human SIU referral
    r_siu_claimant = await client.post(
        f"/v1/adjuster/claims/{claim_id}/siu-refer",
        json={"reason": "Unusual duplicate invoice timestamps"},
        headers=auth_headers_carrier_a_claimant,
    )
    assert r_siu_claimant.status_code == 403

    r_siu = await client.post(
        f"/v1/adjuster/claims/{claim_id}/siu-refer",
        json={"reason": "Unusual duplicate invoice timestamps"},
        headers=auth_headers_carrier_a_adjuster,
    )
    assert r_siu.status_code == 200
    assert r_siu.json()["referred"] is True

    # Customer-facing claim view has ZERO SIU leakage
    c_view = await client.get(f"/v1/claims/{claim_id}", headers=auth_headers_carrier_a_claimant)
    assert c_view.status_code == 200
    ExplanationService.assert_user_safe_payload(c_view.json())

    # Adjuster override with mandatory reason
    r_ov = await client.post(
        f"/v1/adjuster/claims/{claim_id}/override",
        json={
            "claimVersion": 1,
            "outcome": "denied",
            "summary": "Denied after supervisor review.",
            "citedClauses": [
                {"clauseId": "carrier_a:2024.1:SEC-I-EXCL-WATER:6", "excerpt": "Flood", "explanation": "Excluded"}
            ],
            "nextSteps": ["Review appeal options."],
            "overrideReason": "Supervisor confirmed flood water line outside policy coverage.",
        },
        headers=auth_headers_carrier_a_adjuster,
    )
    assert r_ov.status_code == 200
    assert r_ov.json()["version"] == 2

    async with session_factory() as db:
        logs = list(
            (await db.execute(select(AuditLog).where(AuditLog.claim_id == claim_id))).scalars().all()
        )
        events = {l.event_type for l in logs}
        assert "claim.siu_referred" in events
        assert "claim.decision_overridden" in events


@pytest.mark.asyncio
async def test_idempotency_purge_preserves_permanent_session_uniqueness(
    client, session_factory, auth_headers_carrier_a_claimant
):
    session_id, revision, ev_id = await ready_session(client, auth_headers_carrier_a_claimant)
    idem = key("purge")
    sub = await submit(client, auth_headers_carrier_a_claimant, session_id, revision, [ev_id], idem=idem)
    assert sub.status_code == 201
    original_claim_id = sub.json()["claimId"]

    # Age idempotency record past 30 days and purge it
    async with session_factory() as db:
        row = (
            await db.execute(select(IdempotencyKey).where(IdempotencyKey.key == idem))
        ).scalars().first()
        row.created_at = datetime.now(timezone.utc) - timedelta(days=35)
        await db.commit()

        purged = await IdempotencyService.purge_expired_keys(db, retention_days=30)
        assert purged >= 1

    # Re-submitting the SAME session after key purge still returns existing claim (0 duplicates!)
    replay = await submit(client, auth_headers_carrier_a_claimant, session_id, revision, [ev_id])
    assert replay.status_code == 200
    assert replay.json()["claimId"] == original_claim_id
