import hashlib
import json
import uuid

# Real file signatures: the server validates magic bytes, not the client Content-Type.
JPEG = b"\xff\xd8\xff\xe0" + b"claims-copilot-test-image-" * 4
PNG = b"\x89PNG\r\n\x1a\n" + b"png-body-" * 4
PDF = b"%PDF-1.4\n" + b"pdf-body-" * 4


def key(prefix: str = "idem") -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


async def create_session(client, headers, policy_id="POL-A-HO3-001", idem=None):
    return await client.post(
        "/v1/sessions",
        headers={**headers, "Idempotency-Key": idem or key("ses")},
        json={"policyId": policy_id, "peril": "water_non_weather", "lossDate": "2026-11-20"},
    )


async def advance(client, headers, session_id, turn="t1", text="Burst pipe flooded the kitchen."):
    return await client.post(
        f"/v1/sessions/{session_id}/messages",
        headers={**headers, "Idempotency-Key": key("msg")},
        json={"clientTurnId": turn, "inReplyTo": "m1", "text": text},
    )


async def upload(
    client,
    headers,
    session_id,
    content=JPEG,
    content_type="image/jpeg",
    name="photo.jpg",
    slot="damage_photo",
    declared_sha=None,
    idem=None,
):
    return await client.post(
        f"/v1/sessions/{session_id}/evidence",
        headers={**headers, "Idempotency-Key": idem or key("evi")},
        files={"file": (name, content, content_type)},
        data={
            "metadata": json.dumps(
                {"slotId": slot, "sha256": declared_sha or sha(content), "source": "camera"}
            )
        },
    )


async def ready_session(client, headers, policy_id="POL-A-HO3-001"):
    """Create a session, advance to summary, upload one accepted photo.

    Returns (session_id, revision, evidence_id)."""
    res = await create_session(client, headers, policy_id)
    assert res.status_code == 201, res.text
    session_id = res.json()["sessionId"]
    res = await advance(client, headers, session_id)
    assert res.status_code == 200, res.text
    revision = res.json()["revision"]
    res = await upload(client, headers, session_id)
    assert res.status_code == 201, res.text
    assert res.json()["status"] == "accepted"
    return session_id, revision, res.json()["evidenceId"]


def submit_body(session_id, revision, evidence_ids):
    return {
        "sessionId": session_id,
        "confirmedRevision": revision,
        "attested": True,
        "evidenceIds": evidence_ids,
    }


async def submit(client, headers, session_id, revision, evidence_ids, idem=None):
    return await client.post(
        "/v1/claims",
        headers={**headers, "Idempotency-Key": idem or key("sub")},
        json=submit_body(session_id, revision, evidence_ids),
    )


APPROVAL = {
    "claimVersion": 1,
    "outcome": "approved",
    "summary": "Covered under Coverage A.",
    "citedClauses": [
        {"clauseId": "POL-A:SEC1:COVA:P14", "excerpt": "We cover sudden discharge.", "explanation": "Applies."}
    ],
    "nextSteps": ["Payment issued."],
}
