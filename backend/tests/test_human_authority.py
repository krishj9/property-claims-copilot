import pytest
from sqlalchemy import select

from app.db.models import Claim, ClaimResolution
from tests.helpers import APPROVAL, ready_session, submit


async def submitted_claim(client, claimant):
    session_id, rev, evidence_id = await ready_session(client, claimant)
    res = await submit(client, claimant, session_id, rev, [evidence_id])
    assert res.status_code == 201
    return res.json()["claimId"]


@pytest.mark.asyncio
async def test_outcome_requires_human_approval_of_current_version(
    client, auth_headers_carrier_a_claimant, auth_headers_carrier_a_adjuster, session_factory
):
    h, adj = auth_headers_carrier_a_claimant, auth_headers_carrier_a_adjuster
    claim_id = await submitted_claim(client, h)
    url = f"/v1/adjuster/claims/{claim_id}/approve"

    # No outcome before approval.
    res = await client.get(f"/v1/claims/{claim_id}/outcome", headers=h)
    assert res.status_code == 409 and res.json()["code"] == "CLAIM_NOT_RESOLVED"

    # A claimant cannot approve their own claim.
    res = await client.post(url, headers=h, json=APPROVAL)
    assert res.status_code == 403

    # Wrong claim version -> 409, claim stays unresolved.
    res = await client.post(url, headers=adj, json={**APPROVAL, "claimVersion": 7})
    assert res.status_code == 409 and res.json()["code"] == "VERSION_CONFLICT"

    # Invalid outcome / > 2 clauses are rejected.
    res = await client.post(url, headers=adj, json={**APPROVAL, "outcome": "paid_in_full"})
    assert res.status_code == 422
    clause = APPROVAL["citedClauses"][0]
    res = await client.post(url, headers=adj, json={**APPROVAL, "citedClauses": [clause] * 3})
    assert res.status_code == 422
    res = await client.get(f"/v1/claims/{claim_id}/outcome", headers=h)
    assert res.status_code == 409

    # Valid approval.
    res = await client.post(url, headers=adj, json=APPROVAL)
    assert res.status_code == 200
    res = await client.get(f"/v1/claims/{claim_id}/outcome", headers=h)
    assert res.status_code == 200 and res.json()["outcome"] == "approved"

    # B10: second approval is a clean 409, not a 500, and changes nothing.
    res = await client.post(url, headers=adj, json={**APPROVAL, "outcome": "denied"})
    assert res.status_code == 409 and res.json()["code"] == "CLAIM_ALREADY_RESOLVED"
    res = await client.get(f"/v1/claims/{claim_id}/outcome", headers=h)
    assert res.json()["outcome"] == "approved"

    # B10: a stale approval (claim revision moved on) is no longer shown to the customer.
    async with session_factory() as s:
        claim = (await s.execute(select(Claim))).scalars().one()
        claim.version = 2
        await s.commit()
    res = await client.get(f"/v1/claims/{claim_id}/outcome", headers=h)
    assert res.status_code == 409 and res.json()["code"] == "CLAIM_NOT_RESOLVED"
    async with session_factory() as s:
        assert len((await s.execute(select(ClaimResolution))).scalars().all()) == 1


@pytest.mark.asyncio
async def test_other_tenants_adjuster_cannot_approve(
    client, auth_headers_carrier_a_claimant, auth_headers_carrier_b_adjuster
):
    claim_id = await submitted_claim(client, auth_headers_carrier_a_claimant)
    res = await client.post(
        f"/v1/adjuster/claims/{claim_id}/approve", headers=auth_headers_carrier_b_adjuster, json=APPROVAL
    )
    assert res.status_code == 404
