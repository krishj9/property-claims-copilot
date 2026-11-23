import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.db.models import Claim, EvidenceItem, IdempotencyKey, IntakeSession, OutboxEvent, AuditLog
from app.services.idempotency_service import IdempotencyService
from tests.helpers import (
    JPEG,
    advance,
    create_session,
    key,
    ready_session,
    sha,
    submit,
    submit_body,
    upload,
)


async def count(factory, model):
    async with factory() as s:
        return (await s.execute(select(func.count()).select_from(model))).scalar()


@pytest.mark.asyncio
async def test_submit_replay_conflict_and_session_uniqueness(
    client, auth_headers_carrier_a_claimant, session_factory
):
    h = auth_headers_carrier_a_claimant
    session_id, rev, evidence_id = await ready_session(client, h)
    idem = key("submit")

    first = await submit(client, h, session_id, rev, [evidence_id], idem)
    assert first.status_code == 201

    # Exact replay -> 200 with the stored original body.
    replay = await submit(client, h, session_id, rev, [evidence_id], idem)
    assert replay.status_code == 200 and replay.json() == first.json()

    # Same key, different payload -> terminal 409.
    conflict = await submit(client, h, session_id, rev + 1, [evidence_id], idem)
    assert conflict.status_code == 409 and conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"

    # B6: new key + equivalent payload (lost key) resolves to the SAME claim with 200.
    again = await submit(client, h, session_id, rev, [evidence_id], key("submit"))
    assert again.status_code == 200
    assert again.json()["claimId"] == first.json()["claimId"]

    # New key + non-equivalent payload -> CLAIM_ALREADY_EXISTS.
    other = await submit(client, h, session_id, rev + 5, [evidence_id], key("submit"))
    assert other.status_code == 409 and other.json()["code"] == "CLAIM_ALREADY_EXISTS"

    # Exactly one claim / outbox event / audit row, evidence linked.
    assert await count(session_factory, Claim) == 1
    assert await count(session_factory, OutboxEvent) == 1
    assert await count(session_factory, AuditLog) == 1
    async with session_factory() as s:
        ev = (await s.execute(select(EvidenceItem))).scalars().one()
        assert ev.claim_id == first.json()["claimId"] and ev.expires_at is None
        assert (await s.execute(select(IntakeSession))).scalars().one().state == "submitted"


@pytest.mark.asyncio
async def test_in_progress_returns_409_with_retry_after(
    client, auth_headers_carrier_a_claimant, session_factory
):
    h = auth_headers_carrier_a_claimant
    idem = key("inprog")
    fp = IdempotencyService.fingerprint(
        {
            "op": "submit_claim",
            "sessionId": "ses_dummy",
            "confirmedRevision": 1,
            "attested": True,
            "evidenceIds": [],
        }
    )
    async with session_factory() as s:
        s.add(
            IdempotencyKey(
                tenant_id="carrier_a", actor_id="usr_a1_claimant", key=idem,
                request_sha256=fp, status="in_progress",
            )
        )
        await s.commit()
    res = await submit(client, h, "ses_dummy", 1, [], idem)
    assert res.status_code == 409 and res.json()["code"] == "SUBMISSION_IN_PROGRESS"
    assert res.headers["retry-after"] == "2"


@pytest.mark.asyncio
async def test_stale_in_progress_lease_is_taken_over(
    client, auth_headers_carrier_a_claimant, session_factory
):
    h = auth_headers_carrier_a_claimant
    session_id, rev, evidence_id = await ready_session(client, h)
    idem = key("stale")
    fp = IdempotencyService.fingerprint(
        {
            "op": "submit_claim", "sessionId": session_id, "confirmedRevision": rev,
            "attested": True, "evidenceIds": [evidence_id],
        }
    )
    async with session_factory() as s:
        s.add(
            IdempotencyKey(
                tenant_id="carrier_a", actor_id="usr_a1_claimant", key=idem, request_sha256=fp,
                status="in_progress",
                created_at=datetime.now(timezone.utc) - timedelta(seconds=600),
            )
        )
        await s.commit()
    res = await submit(client, h, session_id, rev, [evidence_id], idem)
    assert res.status_code == 201


@pytest.mark.asyncio
async def test_failed_submit_releases_key_so_client_can_repair(
    client, auth_headers_carrier_a_claimant, session_factory
):
    h = auth_headers_carrier_a_claimant
    session_id, rev, evidence_id = await ready_session(client, h)
    idem = key("repair")
    bad = await submit(client, h, session_id, rev, [], idem)  # no evidence
    assert bad.status_code == 422 and bad.json()["code"] == "REQUIRED_EVIDENCE_MISSING"
    # The failed attempt must not leave an in_progress key behind (it would block the repair).
    async with session_factory() as s:
        rows = (await s.execute(select(IdempotencyKey).where(IdempotencyKey.key == idem))).scalars().all()
        assert rows == []
    good = await submit(client, h, session_id, rev, [evidence_id], idem)
    assert good.status_code == 201


@pytest.mark.asyncio
async def test_concurrent_submits_create_exactly_one_claim(
    client, auth_headers_carrier_a_claimant, session_factory
):
    h = auth_headers_carrier_a_claimant
    session_id, rev, evidence_id = await ready_session(client, h)
    idem = key("race")
    results = await asyncio.gather(
        *[submit(client, h, session_id, rev, [evidence_id], idem) for _ in range(4)],
        return_exceptions=True,
    )
    assert not [r for r in results if isinstance(r, Exception)], results
    statuses = sorted(r.status_code for r in results)
    assert statuses.count(201) == 1, statuses
    assert set(statuses) <= {200, 201, 409}, statuses
    assert await count(session_factory, Claim) == 1
    assert await count(session_factory, OutboxEvent) == 1


@pytest.mark.asyncio
async def test_concurrent_submits_with_different_keys_create_one_claim(
    client, auth_headers_carrier_a_claimant, session_factory
):
    h = auth_headers_carrier_a_claimant
    session_id, rev, evidence_id = await ready_session(client, h)
    results = await asyncio.gather(
        *[submit(client, h, session_id, rev, [evidence_id], key("race")) for _ in range(3)],
        return_exceptions=True,
    )
    assert not [r for r in results if isinstance(r, Exception)], results
    assert sorted(r.status_code for r in results).count(201) == 1
    assert await count(session_factory, Claim) == 1
    assert await count(session_factory, OutboxEvent) == 1


@pytest.mark.asyncio
async def test_other_writes_are_idempotent(
    client, auth_headers_carrier_a_claimant, session_factory
):
    h = auth_headers_carrier_a_claimant

    # create session
    idem = key("ses")
    a = await create_session(client, h, idem=idem)
    b = await create_session(client, h, idem=idem)
    assert a.status_code == b.status_code == 201
    assert a.json()["sessionId"] == b.json()["sessionId"]
    assert await count(session_factory, IntakeSession) == 1
    # same key, different request -> conflict
    c = await client.post(
        "/v1/sessions", headers={**h, "Idempotency-Key": idem}, json={"policyId": "POL-A-HO3-001", "peril": "fire"}
    )
    assert c.status_code == 409 and c.json()["code"] == "IDEMPOTENCY_CONFLICT"

    # messages
    session_id = a.json()["sessionId"]
    msg_key = key("msg")
    body = {"clientTurnId": "t1", "inReplyTo": "m1", "text": "hello there"}
    m1 = await client.post(f"/v1/sessions/{session_id}/messages", headers={**h, "Idempotency-Key": msg_key}, json=body)
    m2 = await client.post(f"/v1/sessions/{session_id}/messages", headers={**h, "Idempotency-Key": msg_key}, json=body)
    assert m1.status_code == m2.status_code == 200 and m1.json() == m2.json()
    assert m1.json()["revision"] == 2  # advanced once, not twice

    # evidence upload: same key + same file -> same evidence, one row
    ev_key = key("evi")
    u1 = await upload(client, h, session_id, idem=ev_key)
    u2 = await upload(client, h, session_id, idem=ev_key)
    assert u1.status_code == u2.status_code == 201
    assert u1.json()["evidenceId"] == u2.json()["evidenceId"]
    assert await count(session_factory, EvidenceItem) == 1
    # same key, different file -> conflict
    u3 = await upload(client, h, session_id, content=JPEG + b"different", idem=ev_key)
    assert u3.status_code == 409 and u3.json()["code"] == "IDEMPOTENCY_CONFLICT"

    # device registration
    dev_key = key("dev")
    payload = {"installationId": "inst-1", "platform": "ios"}
    d1 = await client.put("/v1/devices/inst-1", headers={**h, "Idempotency-Key": dev_key}, json=payload)
    d2 = await client.put("/v1/devices/inst-1", headers={**h, "Idempotency-Key": dev_key}, json=payload)
    assert d1.status_code == d2.status_code == 200 and d1.json() == d2.json()
