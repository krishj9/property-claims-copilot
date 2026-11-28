import uuid
from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import select

from app.auth import create_dev_token
from app.db.models import AuditLog, Claim, EvidenceItem, PartnerDelegation


@pytest.mark.asyncio
async def test_mcp_requires_authentication(client):
    resp = await client.post("/mcp/tools/get_policy_snapshot", json={"policyId": "POL-A-HO3-001"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_mcp_rejects_non_allowlisted_or_write_tools(client):
    adj_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'adj_a_staff', 'adjuster')}"}
    for bad_tool in ["approve_claim", "execute_sql", "read_file", "fetch_url"]:
        resp = await client.post(f"/mcp/tools/{bad_tool}", json={}, headers=adj_headers)
        assert resp.status_code == 403
        assert resp.json()["code"] == "MCP_TOOL_NOT_ALLOWLISTED"


@pytest.mark.asyncio
async def test_mcp_rbac_denies_partner_and_claimant_fraud_screening(client, session_factory):
    claim_id = f"clm_rbac_{uuid.uuid4().hex[:8]}"
    async with session_factory() as db:
        db.add(
            Claim(
                claim_id=claim_id,
                tenant_id="carrier_a",
                actor_id="usr_a1_claimant",
                session_id=f"ses_{uuid.uuid4().hex[:8]}",
                claim_reference="CLM-2026-RBAC1",
                status="adjuster_review",
                version=1,
                attested_revision=1,
                snapshot={"policyId": "POL-A-HO3-001", "evidenceIds": [], "slots": {}},
            )
        )
        await db.commit()

    # Claimant CANNOT call screen_claim_fraud
    claimant_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'usr_a1_claimant', 'claimant')}"}
    r_claimant = await client.post(
        "/mcp/tools/screen_claim_fraud",
        json={"claimId": claim_id, "claimVersion": "1"},
        headers=claimant_headers,
    )
    assert r_claimant.status_code == 403
    assert r_claimant.json()["code"] == "MCP_TOOL_FORBIDDEN"

    # Partner CANNOT call screen_claim_fraud or policy tools
    partner_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'partner_acme_inspect', 'partner')}"}
    r_partner_fraud = await client.post(
        "/mcp/tools/screen_claim_fraud",
        json={"claimId": claim_id, "claimVersion": "1"},
        headers=partner_headers,
    )
    assert r_partner_fraud.status_code == 403

    r_partner_pol = await client.post(
        "/mcp/tools/get_policy_snapshot",
        json={"policyId": "POL-A-HO3-001"},
        headers=partner_headers,
    )
    assert r_partner_pol.status_code == 403

    # Verify denied calls are audited
    async with session_factory() as db:
        denied_logs = list(
            (
                await db.execute(
                    select(AuditLog).where(
                        AuditLog.tenant_id == "carrier_a",
                        AuditLog.event_type == "mcp.tool_denied",
                    )
                )
            ).scalars().all()
        )
        assert len(denied_logs) >= 3


@pytest.mark.asyncio
async def test_mcp_cross_tenant_isolation_and_strict_schema(client, session_factory):
    """Carrier A token cannot read Carrier B policy or claim, and extra caller tenantId is rejected."""
    adj_a_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'adj_a_staff', 'adjuster')}"}

    # Cross-tenant policy snapshot -> 404
    r_cross = await client.post(
        "/mcp/tools/get_policy_snapshot",
        json={"policyId": "POL-B-HO3-002"},
        headers=adj_a_headers,
    )
    assert r_cross.status_code == 404

    # Attempting to pass caller-supplied tenantId fails strict schema (additionalProperties: false)
    r_extra = await client.post(
        "/mcp/tools/get_policy_snapshot",
        json={"policyId": "POL-B-HO3-002", "tenantId": "carrier_b"},
        headers=adj_a_headers,
    )
    assert r_extra.status_code == 422
    assert r_extra.json()["code"] == "MCP_INVALID_INPUT"


@pytest.mark.asyncio
async def test_mcp_partner_evidence_scoped_to_active_delegation(client, session_factory):
    claim_id = f"clm_pdel_{uuid.uuid4().hex[:8]}"
    async with session_factory() as db:
        db.add(
            Claim(
                claim_id=claim_id,
                tenant_id="carrier_a",
                actor_id="usr_a1_claimant",
                session_id=f"ses_{uuid.uuid4().hex[:8]}",
                claim_reference="CLM-2026-PDEL1",
                status="adjuster_review",
                version=1,
                attested_revision=1,
                snapshot={"policyId": "POL-A-HO3-001", "evidenceIds": ["ev_ok", "ev_private"], "slots": {}},
            )
        )
        db.add_all(
            [
                EvidenceItem(
                    evidence_id="ev_ok",
                    tenant_id="carrier_a",
                    session_id="ses_1",
                    claim_id=claim_id,
                    slot_id="damage_photo",
                    status="accepted",
                    sha256="b" * 64,
                    media_type="image/jpeg",
                    file_name="roof.jpg",
                    object_key="carrier_a/ev_ok.jpg",
                ),
                EvidenceItem(
                    evidence_id="ev_private",
                    tenant_id="carrier_a",
                    session_id="ses_1",
                    claim_id=claim_id,
                    slot_id="bank_doc",
                    status="accepted",
                    sha256="c" * 64,
                    media_type="application/pdf",
                    file_name="private.pdf",
                    object_key="carrier_a/ev_private.pdf",
                ),
            ]
        )
        await db.commit()

    partner_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'partner_acme_inspect', 'partner')}"}

    # Without delegation -> 403
    r_no_del = await client.post("/mcp/tools/get_claim_evidence", json={"claimId": claim_id}, headers=partner_headers)
    assert r_no_del.status_code == 403

    # Create active delegation for ONLY ev_ok
    async with session_factory() as db:
        db.add(
            PartnerDelegation(
                delegation_id="del_mcp_1",
                tenant_id="carrier_a",
                claim_id=claim_id,
                claim_version=1,
                partner_id="partner_acme_inspect",
                evidence_ids=["ev_ok"],
                status="active",
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
                created_by="adj_a_staff",
            )
        )
        await db.commit()

    r_ok = await client.post("/mcp/tools/get_claim_evidence", json={"claimId": claim_id}, headers=partner_headers)
    assert r_ok.status_code == 200
    returned_ids = [i["evidenceId"] for i in r_ok.json()["items"]]
    assert returned_ids == ["ev_ok"]  # ev_private is NOT visible!
