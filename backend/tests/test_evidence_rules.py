from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.db.models import EvidenceItem
from app.services.evidence_service import EvidenceService
from tests.helpers import JPEG, PDF, PNG, advance, create_session, key, ready_session, sha, submit, upload

EICAR = b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE"


@pytest.mark.asyncio
async def test_accepts_jpeg_png_pdf_and_serverside_signature_checks(
    client, auth_headers_carrier_a_claimant
):
    h = auth_headers_carrier_a_claimant
    sid = (await create_session(client, h)).json()["sessionId"]

    for content, ctype, name in [(JPEG, "image/jpeg", "a.jpg"), (PNG, "image/png", "a.png"), (PDF, "application/pdf", "a.pdf")]:
        res = await upload(client, h, sid, content=content, content_type=ctype, name=name)
        assert res.status_code == 201 and res.json()["status"] == "accepted", res.text
        assert res.json()["mediaType"] == ctype

    # Declared type lies about the bytes -> 415 (signature, not Content-Type, is trusted).
    res = await upload(client, h, sid, content=PNG, content_type="image/jpeg", name="x.jpg")
    assert res.status_code == 415 and res.json()["code"] == "MEDIA_TYPE_MISMATCH"
    # Unsupported / unrecognised bytes.
    res = await upload(client, h, sid, content=b"not an image at all", content_type="image/jpeg")
    assert res.status_code == 415 and res.json()["code"] == "UNSUPPORTED_MEDIA_TYPE"
    res = await upload(client, h, sid, content=b"GIF89a-----", content_type="image/gif")
    assert res.status_code == 415
    # Empty file.
    res = await upload(client, h, sid, content=b"", content_type="image/jpeg")
    assert res.status_code == 422 and res.json()["code"] == "EMPTY_FILE"
    # Path traversal in file name is neutralised.
    res = await upload(client, h, sid, content=JPEG + b"1", name="../../etc/passwd.jpg")
    assert res.status_code == 201 and res.json()["fileName"] == "passwd.jpg"


@pytest.mark.asyncio
async def test_size_limit_10mib(client, auth_headers_carrier_a_claimant):
    h = auth_headers_carrier_a_claimant
    sid = (await create_session(client, h)).json()["sessionId"]
    ok = JPEG + b"0" * (10 * 1024 * 1024 - len(JPEG))  # exactly 10 MiB
    assert (await upload(client, h, sid, content=ok)).status_code == 201
    too_big = ok + b"0"  # 10 MiB + 1 byte
    res = await upload(client, h, sid, content=too_big)
    assert res.status_code == 413 and res.json()["code"] == "FILE_TOO_LARGE"


@pytest.mark.asyncio
async def test_attachment_cap_ignores_rejected_files(client, auth_headers_carrier_a_claimant):
    h = auth_headers_carrier_a_claimant
    sid = (await create_session(client, h)).json()["sessionId"]
    # A rejected upload must not consume the 10-file budget.
    bad = await upload(client, h, sid, content=JPEG + b"bad", declared_sha="0" * 64)
    assert bad.json()["status"] == "rejected"
    for i in range(10):
        res = await upload(client, h, sid, content=JPEG + str(i).encode())
        assert res.status_code == 201, (i, res.text)
    res = await upload(client, h, sid, content=JPEG + b"eleventh")
    assert res.status_code == 422 and res.json()["code"] == "MAX_ATTACHMENTS_EXCEEDED"


@pytest.mark.asyncio
async def test_checksum_mismatch_and_malware_are_rejected_and_block_submit(
    client, auth_headers_carrier_a_claimant
):
    h = auth_headers_carrier_a_claimant
    sid, rev, good_id = await ready_session(client, h)

    bad = await upload(client, h, sid, content=JPEG + b"x", declared_sha="f" * 64)
    assert bad.status_code == 201 and bad.json()["status"] == "rejected"
    virus = await upload(client, h, sid, content=JPEG + EICAR)
    assert virus.json()["status"] == "rejected"

    for rejected in (bad.json()["evidenceId"], virus.json()["evidenceId"]):
        res = await submit(client, h, sid, rev, [good_id, rejected])
        assert res.status_code == 422 and res.json()["code"] == "EVIDENCE_NOT_ACCEPTED"


@pytest.mark.asyncio
async def test_submit_requires_required_slot_and_session_owned_evidence(
    client, auth_headers_carrier_a_claimant
):
    h = auth_headers_carrier_a_claimant
    sid, rev, good_id = await ready_session(client, h)

    # An accepted file in a NON-required slot does not satisfy the required slot.
    sid2 = (await create_session(client, h)).json()["sessionId"]
    await advance(client, h, sid2)
    optional = await upload(client, h, sid2, slot="receipt", content=JPEG + b"r")
    assert optional.json()["status"] == "accepted"
    res = await submit(client, h, sid2, 2, [optional.json()["evidenceId"]])
    assert res.status_code == 422 and res.json()["code"] == "REQUIRED_EVIDENCE_MISSING"

    # Evidence from another session / non-existent IDs are rejected, not silently dropped.
    res = await submit(client, h, sid2, 2, [good_id])
    assert res.status_code == 422 and res.json()["code"] == "EVIDENCE_NOT_FOUND"
    res = await submit(client, h, sid, rev, [good_id, "evi_doesnotexist"])
    assert res.status_code == 422 and res.json()["code"] == "EVIDENCE_NOT_FOUND"

    # Empty manifest.
    res = await submit(client, h, sid, rev, [])
    assert res.status_code == 422

    # Not-yet-summarised session cannot be submitted.
    sid3 = (await create_session(client, h)).json()["sessionId"]
    up = await upload(client, h, sid3, content=JPEG + b"3")
    res = await submit(client, h, sid3, 1, [up.json()["evidenceId"]])
    assert res.status_code == 409 and res.json()["code"] == "SESSION_NOT_READY"

    # And the valid manifest still works.
    assert (await submit(client, h, sid, rev, [good_id])).status_code == 201


@pytest.mark.asyncio
async def test_same_tenant_other_claimant_cannot_access(
    client, auth_headers_carrier_a_claimant, auth_headers_carrier_a_claimant2, auth_headers_carrier_a_adjuster
):
    owner, other, adj = auth_headers_carrier_a_claimant, auth_headers_carrier_a_claimant2, auth_headers_carrier_a_adjuster
    sid, rev, evidence_id = await ready_session(client, owner)

    # Session + session evidence + upload + messages are owner-only (404, no existence leak).
    assert (await client.get(f"/v1/sessions/{sid}", headers=other)).status_code == 404
    assert (await client.get(f"/v1/sessions/{sid}/evidence/{evidence_id}", headers=other)).status_code == 404
    assert (await upload(client, other, sid, content=JPEG + b"z")).status_code == 404
    assert (await advance(client, other, sid, turn="evil")).status_code == 404
    assert (await submit(client, other, sid, rev, [evidence_id])).status_code == 404
    # Owner and same-tenant adjuster can read.
    assert (await client.get(f"/v1/sessions/{sid}/evidence/{evidence_id}", headers=owner)).status_code == 200
    assert (await client.get(f"/v1/sessions/{sid}/evidence/{evidence_id}", headers=adj)).status_code == 200

    claim_id = (await submit(client, owner, sid, rev, [evidence_id])).json()["claimId"]
    base = f"/v1/claims/{claim_id}"
    assert (await client.get(base, headers=other)).status_code == 404
    assert (await client.get(f"{base}/evidence/{evidence_id}", headers=other)).status_code == 404
    assert (await client.get(f"{base}/requests", headers=other)).status_code == 404
    assert (await client.get(f"{base}/outcome", headers=other)).status_code == 404
    assert (await client.get("/v1/claims", headers=other)).json()["items"] == []
    # owner + adjuster ok
    assert (await client.get(f"{base}/evidence/{evidence_id}", headers=owner)).status_code == 200
    assert (await client.get(f"{base}/requests", headers=owner)).json() == []
    assert (await client.get(f"{base}/evidence/{evidence_id}", headers=adj)).status_code == 200


@pytest.mark.asyncio
async def test_claim_evidence_upload_after_submission(client, auth_headers_carrier_a_claimant):
    h = auth_headers_carrier_a_claimant
    sid, rev, evidence_id = await ready_session(client, h)
    claim_id = (await submit(client, h, sid, rev, [evidence_id])).json()["claimId"]
    # Session is closed for new session uploads...
    res = await upload(client, h, sid, content=JPEG + b"late")
    assert res.status_code == 409 and res.json()["code"] == "SESSION_CLOSED"
    # ...but the claim endpoint accepts follow-up evidence (validated identically).
    import json as _json
    content = PDF
    res = await client.post(
        f"/v1/claims/{claim_id}/evidence",
        headers={**h, "Idempotency-Key": key("cev")},
        files={"file": ("extra.pdf", content, "application/pdf")},
        data={"metadata": _json.dumps({"slotId": "receipt", "sha256": sha(content), "source": "files"})},
    )
    assert res.status_code == 201 and res.json()["status"] == "accepted"


@pytest.mark.asyncio
async def test_unsubmitted_evidence_expires_after_7_days(
    client, auth_headers_carrier_a_claimant, session_factory
):
    h = auth_headers_carrier_a_claimant
    sid = (await create_session(client, h)).json()["sessionId"]
    kept = await upload(client, h, sid, content=JPEG + b"keep")
    stale = await upload(client, h, sid, content=JPEG + b"stale")
    async with session_factory() as s:
        item = (
            await s.execute(select(EvidenceItem).where(EvidenceItem.evidence_id == stale.json()["evidenceId"]))
        ).scalars().one()
        assert item.expires_at is not None
        item.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        await s.commit()
    # Expired evidence is already invisible, then purged.
    res = await client.get(f"/v1/sessions/{sid}/evidence/{stale.json()['evidenceId']}", headers=h)
    assert res.status_code == 404
    async with session_factory() as s:
        assert await EvidenceService.purge_expired_evidence(s) == 1
    res = await client.get(f"/v1/sessions/{sid}/evidence/{kept.json()['evidenceId']}", headers=h)
    assert res.status_code == 200
