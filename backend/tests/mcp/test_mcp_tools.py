import json
import uuid
from pathlib import Path
import jsonschema
import pytest

from app.auth import create_dev_token
from app.db.models import Claim, EvidenceItem
from app.mcp.server import mcp_server
from app.services.corpus_service import CorpusService

REPO_ROOT = Path(__file__).resolve().parents[3]
MCP_CONTRACT = json.loads((REPO_ROOT / "specs" / "mcp-tools.json").read_text(encoding="utf-8"))
TOOL_SCHEMAS = {t["name"]: t for t in MCP_CONTRACT["tools"]}


@pytest.fixture(autouse=True)
async def seed_corpora(session_factory):
    async with session_factory() as db:
        await CorpusService.ingest_carrier_corpus(
            db, "carrier_a", str(REPO_ROOT / "fixtures" / "policies" / "carrier_a"), "2024.1"
        )
        await CorpusService.ingest_carrier_corpus(
            db, "carrier_b", str(REPO_ROOT / "fixtures" / "policies" / "carrier_b"), "2024.2"
        )


@pytest.mark.asyncio
async def test_mcp_sdk_registers_exact_four_allowlisted_tools():
    tools = await mcp_server.list_tools()
    names = {t.name for t in tools}
    assert names == {
        "get_policy_snapshot",
        "search_policy_clauses",
        "get_claim_evidence",
        "screen_claim_fraud",
    }


@pytest.mark.asyncio
async def test_mcp_all_four_tools_match_contract_schemas(client, session_factory):
    claim_id = f"clm_mcp_{uuid.uuid4().hex[:8]}"
    async with session_factory() as db:
        db.add(
            Claim(
                claim_id=claim_id,
                tenant_id="carrier_a",
                actor_id="usr_a1_claimant",
                session_id=f"ses_{uuid.uuid4().hex[:8]}",
                claim_reference="CLM-2026-MCP01",
                status="adjuster_review",
                version=1,
                attested_revision=1,
                snapshot={
                    "policyId": "POL-A-HO3-001",
                    "evidenceIds": ["ev_mcp_1"],
                    "slots": {
                        "peril": "water_backup",
                        "lossDate": "2024-05-15T00:00:00Z",
                        "lossDescription": "Sewer backup into basement",
                        "claimedAmount": 4500.0,
                    },
                },
            )
        )
        db.add(
            EvidenceItem(
                evidence_id="ev_mcp_1",
                tenant_id="carrier_a",
                session_id="ses_mcp",
                claim_id=claim_id,
                slot_id="damage_photo",
                status="accepted",
                sha256="a" * 64,
                media_type="image/jpeg",
                file_name="basement.jpg",
                object_key="carrier_a/ev_mcp_1.jpg",
            )
        )
        await db.commit()

    adj_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'adj_a_staff', 'adjuster')}"}

    # 1. get_policy_snapshot
    r1 = await client.post("/mcp/tools/get_policy_snapshot", json={"policyId": "POL-A-HO3-001"}, headers=adj_headers)
    assert r1.status_code == 200
    jsonschema.validate(r1.json(), TOOL_SCHEMAS["get_policy_snapshot"]["outputSchema"])
    assert r1.json()["carrierId"] == "carrier_a"

    # 2. search_policy_clauses
    r2 = await client.post(
        "/mcp/tools/search_policy_clauses",
        json={"policyId": "POL-A-HO3-001", "policyVersion": "2024.1", "query": "water backup sewer drain", "limit": 5},
        headers=adj_headers,
    )
    assert r2.status_code == 200
    jsonschema.validate(r2.json(), TOOL_SCHEMAS["search_policy_clauses"]["outputSchema"])
    assert any("END-WB-01" in c["clauseId"] for c in r2.json()["clauses"])

    # 3. get_claim_evidence (metadata only — no download URLs)
    r3 = await client.post("/mcp/tools/get_claim_evidence", json={"claimId": claim_id}, headers=adj_headers)
    assert r3.status_code == 200
    jsonschema.validate(r3.json(), TOOL_SCHEMAS["get_claim_evidence"]["outputSchema"])
    assert r3.json()["items"][0]["evidenceId"] == "ev_mcp_1"
    assert "object_key" not in r3.json()["items"][0]

    # 4. screen_claim_fraud (adjuster-only, read-only on Claim)
    r4 = await client.post(
        "/mcp/tools/screen_claim_fraud",
        json={"claimId": claim_id, "claimVersion": "1"},
        headers=adj_headers,
    )
    assert r4.status_code == 200
    jsonschema.validate(r4.json(), TOOL_SCHEMAS["screen_claim_fraud"]["outputSchema"])
    assert r4.json()["claimId"] == claim_id
