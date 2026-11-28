import json
import uuid
from pathlib import Path
import jsonschema
import pytest

from app.auth import create_dev_token
from app.db.models import Claim, EvidenceItem
from app.a2a.mock_partner import reset_mock_partner_store
from app.services.inspection_service import UNTRUSTED_PARTNER_START, UNTRUSTED_PARTNER_END

REPO_ROOT = Path(__file__).resolve().parents[3]
A2A_CONTRACT = json.loads((REPO_ROOT / "specs" / "a2a-partner-contract.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def clear_mock_store():
    reset_mock_partner_store()


async def _seed_claim_with_evidence(session_factory, tenant_id="carrier_a", actor_id="usr_a1_claimant"):
    claim_id = f"clm_a2a_{uuid.uuid4().hex[:8]}"
    ev_id = f"ev_a2a_{uuid.uuid4().hex[:8]}"
    async with session_factory() as db:
        db.add(
            Claim(
                claim_id=claim_id,
                tenant_id=tenant_id,
                actor_id=actor_id,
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
                tenant_id=tenant_id,
                session_id="ses_a2a",
                claim_id=claim_id,
                slot_id="damage_photo",
                status="accepted",
                sha256="e" * 64,
                media_type="image/jpeg",
                file_name="roof_damage.jpg",
                object_key=f"{tenant_id}/{ev_id}.jpg",
            )
        )
        await db.commit()
    return claim_id, ev_id


@pytest.mark.asyncio
async def test_a2a_agent_card_discovery(client):
    resp = await client.get("/a2a-mock/.well-known/agent.json")
    assert resp.status_code == 200
    card = resp.json()
    assert card["protocolVersion"] == "0.2.1"
    skill_ids = [s["id"] for s in card["skills"]]
    assert "inspect_property_evidence" in skill_ids


@pytest.mark.asyncio
async def test_a2a_full_inspection_lifecycle_and_contract_fidelity(client, session_factory):
    claim_id, ev_id = await _seed_claim_with_evidence(session_factory)
    adj_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'adj_a_staff', 'adjuster')}"}

    # Dispatch inspection to allowlisted partner
    resp = await client.post(
        f"/v1/adjuster/claims/{claim_id}/inspections",
        json={
            "partnerId": "partner_acme_inspect",
            "instructions": "Inspect roof shingle photos for hail impact patterns.",
            "evidenceIds": [ev_id],
        },
        headers=adj_headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["a2aState"] == "completed"
    assert data["workflowSubstate"] == "adjuster_review"
    # Separate IDs persisted
    assert data["partnerTaskId"].startswith("a2a_task_")
    assert data["delegationId"].startswith("del_")
    assert data["partnerTaskId"] != data["delegationId"]
    assert data["partnerTaskId"] != claim_id

    # Observations are delimited as untrusted partner text
    report = data["report"]
    assert report["revision"] == 1
    assert report["isLate"] is False
    obs_text = report["observations"][0]["text"]
    assert obs_text.startswith(UNTRUSTED_PARTNER_START)
    assert obs_text.endswith(UNTRUSTED_PARTNER_END)

    # Listing inspections returns the stored request and validated report
    list_resp = await client.get(f"/v1/adjuster/claims/{claim_id}/inspections", headers=adj_headers)
    assert list_resp.status_code == 200
    assert len(list_resp.json()["requests"]) == 1
    assert len(list_resp.json()["reports"]) == 1


@pytest.mark.asyncio
async def test_a2a_input_required_routes_to_adjuster_review(client, session_factory):
    claim_id, ev_id = await _seed_claim_with_evidence(session_factory)
    adj_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'adj_a_staff', 'adjuster')}"}

    resp = await client.post(
        f"/v1/adjuster/claims/{claim_id}/inspections",
        json={
            "partnerId": "partner_acme_inspect",
            "instructions": "Inspect roof photos.",
            "evidenceIds": [ev_id],
            "simulationMode": "input_required",
        },
        headers=adj_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["a2aState"] == "input_required"
    assert resp.json()["workflowSubstate"] == "adjuster_review"
