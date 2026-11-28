import uuid
from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import select

from app.auth import ProblemException, TenantContext, create_dev_token
from app.db.models import Claim, EvidenceItem, PartnerAccessRef
from app.services.delegation_service import DelegationService
from app.services.partner_registry import PartnerRegistryService


def test_partner_registry_allowlist_and_denial():
    p = PartnerRegistryService.get_allowlisted_partner("partner_acme_inspect", "carrier_a")
    assert p["partner_id"] == "partner_acme_inspect"
    assert "inspect_property_evidence" in p["allowed_skills"]

    with pytest.raises(ProblemException) as exc:
        PartnerRegistryService.get_allowlisted_partner("https://evil.example.com", "carrier_a")
    assert exc.value.code == "PARTNER_NOT_ALLOWLISTED"

    with pytest.raises(ProblemException) as exc2:
        PartnerRegistryService.get_allowlisted_partner("partner_acme_inspect", "carrier_a", skill_id="approve_claim")
    assert exc2.value.code == "PARTNER_SKILL_NOT_ALLOWLISTED"


@pytest.mark.asyncio
async def test_delegation_and_scoped_evidence_redemption(client, session_factory):
    claim_id = f"clm_del_{uuid.uuid4().hex[:8]}"
    async with session_factory() as db:
        db.add(
            Claim(
                claim_id=claim_id,
                tenant_id="carrier_a",
                actor_id="usr_a1_claimant",
                session_id=f"ses_{uuid.uuid4().hex[:8]}",
                claim_reference="CLM-2026-DEL01",
                status="adjuster_review",
                version=1,
                attested_revision=1,
                snapshot={"policyId": "POL-A-HO3-001", "evidenceIds": ["ev_d1"], "slots": {}},
            )
        )
        db.add(
            EvidenceItem(
                evidence_id="ev_d1",
                tenant_id="carrier_a",
                session_id="ses_d1",
                claim_id=claim_id,
                slot_id="damage_photo",
                status="accepted",
                sha256="d" * 64,
                media_type="image/jpeg",
                file_name="damage.jpg",
                object_key="carrier_a/ev_d1.jpg",
            )
        )
        await db.commit()

        adj_ctx = TenantContext(tenant_id="carrier_a", actor_id="adj_a_staff", role="adjuster")
        delegation, refs = await DelegationService.create_delegation(
            db, adj_ctx, claim_id, "partner_acme_inspect", ["ev_d1"], ttl_seconds=600
        )
        access_ref = refs[0].access_ref

    # 1. Valid authenticated partner redeems access_ref -> 200 OK
    partner_a_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'partner_acme_inspect', 'partner')}"}
    r_ok = await client.get(f"/v1/partner/evidence/{access_ref}", headers=partner_a_headers)
    assert r_ok.status_code == 200
    assert r_ok.json()["evidenceId"] == "ev_d1"
    assert r_ok.json()["sha256"] == "d" * 64

    # 2. Foreign tenant partner token -> 404
    partner_b_headers = {"Authorization": f"Bearer {create_dev_token('carrier_b', 'partner_acme_inspect', 'partner')}"}
    r_foreign = await client.get(f"/v1/partner/evidence/{access_ref}", headers=partner_b_headers)
    assert r_foreign.status_code == 404

    # 3. Wrong partner identity in same tenant -> 404
    other_partner_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'partner_other', 'partner')}"}
    r_other = await client.get(f"/v1/partner/evidence/{access_ref}", headers=other_partner_headers)
    assert r_other.status_code == 404

    # 4. Claimant cannot call partner redemption endpoint -> 403
    claimant_headers = {"Authorization": f"Bearer {create_dev_token('carrier_a', 'usr_a1_claimant', 'claimant')}"}
    r_claimant = await client.get(f"/v1/partner/evidence/{access_ref}", headers=claimant_headers)
    assert r_claimant.status_code == 403

    # 5. Expired access_ref -> 410 ACCESS_REF_EXPIRED
    async with session_factory() as db:
        ref_row = (
            await db.execute(select(PartnerAccessRef).where(PartnerAccessRef.access_ref == access_ref))
        ).scalars().first()
        ref_row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        await db.commit()

    r_exp = await client.get(f"/v1/partner/evidence/{access_ref}", headers=partner_a_headers)
    assert r_exp.status_code == 410
    assert r_exp.json()["code"] == "ACCESS_REF_EXPIRED"
