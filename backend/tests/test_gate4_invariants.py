import asyncio
import pytest
from app.auth import create_dev_token
from app.services.explanation_service import ExplanationService
from tests.helpers import key, ready_session, submit


@pytest.mark.asyncio
async def test_cross_cutting_rest_mcp_a2a_tenant_isolation(
    client,
    auth_headers_carrier_a_claimant,
    auth_headers_carrier_a_adjuster,
    auth_headers_carrier_b_claimant,
    auth_headers_carrier_b_adjuster,
):
    """Verify Carrier B cannot read or act on Carrier A's claim across REST, MCP, and A2A."""
    session_id, revision, ev_id = await ready_session(client, auth_headers_carrier_a_claimant)
    sub = await submit(client, auth_headers_carrier_a_claimant, session_id, revision, [ev_id])
    assert sub.status_code == 201
    claim_id = sub.json()["claimId"]

    # REST cross-tenant reads -> 404
    assert (await client.get(f"/v1/claims/{claim_id}", headers=auth_headers_carrier_b_claimant)).status_code == 404
    assert (await client.get(f"/v1/adjuster/claims/{claim_id}/analysis", headers=auth_headers_carrier_b_adjuster)).status_code == 404

    # MCP cross-tenant reads -> 404
    assert (
        await client.post("/mcp/tools/get_claim_evidence", json={"claimId": claim_id}, headers=auth_headers_carrier_b_adjuster)
    ).status_code == 404
    assert (
        await client.post("/mcp/tools/screen_claim_fraud", json={"claimId": claim_id, "claimVersion": "1"}, headers=auth_headers_carrier_b_adjuster)
    ).status_code == 404

    # A2A cross-tenant inspection request -> 404
    assert (
        await client.post(
            f"/v1/adjuster/claims/{claim_id}/inspections",
            json={"partnerId": "partner_acme_inspect", "instructions": "Inspect", "evidenceIds": [ev_id]},
            headers=auth_headers_carrier_b_adjuster,
        )
    ).status_code == 404

    # Carrier A claimant view is strictly user-safe
    c_view = await client.get(f"/v1/claims/{claim_id}", headers=auth_headers_carrier_a_claimant)
    assert c_view.status_code == 200
    ExplanationService.assert_user_safe_payload(c_view.json())


@pytest.mark.asyncio
async def test_concurrent_approve_race_allows_only_single_winner(
    client, auth_headers_carrier_a_claimant, auth_headers_carrier_a_adjuster
):
    """Two concurrent adjuster approvals on the same claim revision: exactly 1 succeeds (200), 1 conflicts (409)."""
    session_id, revision, ev_id = await ready_session(client, auth_headers_carrier_a_claimant)
    sub = await submit(client, auth_headers_carrier_a_claimant, session_id, revision, [ev_id])
    claim_id = sub.json()["claimId"]

    body = {
        "claimVersion": 1,
        "outcome": "approved",
        "summary": "Approved.",
        "citedClauses": [
            {"clauseId": "carrier_a:2024.1:SEC-I-PERILS:4", "excerpt": "Fire", "explanation": "Covered"}
        ],
        "nextSteps": ["Proceed."],
    }

    r1, r2 = await asyncio.gather(
        client.post(f"/v1/adjuster/claims/{claim_id}/approve", json=body, headers=auth_headers_carrier_a_adjuster),
        client.post(f"/v1/adjuster/claims/{claim_id}/approve", json=body, headers=auth_headers_carrier_a_adjuster),
    )
    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [200, 409]
