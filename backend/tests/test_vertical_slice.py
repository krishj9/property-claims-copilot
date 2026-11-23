import pytest

from tests.helpers import APPROVAL, JPEG, advance, create_session, key, ready_session, sha, submit, upload


@pytest.mark.asyncio
async def test_full_vertical_slice_flow(
    client, auth_headers_carrier_a_claimant, auth_headers_carrier_a_adjuster
):
    h, adj = auth_headers_carrier_a_claimant, auth_headers_carrier_a_adjuster

    assert (await client.get("/health")).json() == {"status": "ok"}

    policies = (await client.get("/v1/policies", headers=h)).json()
    assert [p["policyId"] for p in policies] == ["POL-A-HO3-001"]

    res = await create_session(client, h)
    assert res.status_code == 201
    session = res.json()
    session_id = session["sessionId"]
    assert session["state"] == "intake" and session["revision"] == 1
    assert [m["kind"] for m in session["messages"]] == ["text", "evidence_request"]
    assert session["requiredEvidenceIds"] == []  # nothing accepted yet

    res = await advance(client, h, session_id)
    session = res.json()
    assert session["state"] == "ready" and session["revision"] == 2
    summary = next(m for m in session["messages"] if m["kind"] == "summary_card")
    assert summary["revision"] == 2 and "attestationText" in summary

    res = await upload(client, h, session_id)
    assert res.status_code == 201
    evidence_id = res.json()["evidenceId"]
    assert res.json()["status"] == "accepted" and res.json()["sha256"] == sha(JPEG)

    # B3: the session now reports REAL evidence IDs (not slot names) as required evidence.
    reopened = (await client.get(f"/v1/sessions/{session_id}", headers=h)).json()
    assert reopened["requiredEvidenceIds"] == [evidence_id]

    res = await client.get(f"/v1/sessions/{session_id}/evidence/{evidence_id}", headers=h)
    assert res.status_code == 200 and res.json()["status"] == "accepted"

    # Mobile behaviour: submit exactly what the session reports.
    res = await submit(client, h, session_id, 2, reopened["requiredEvidenceIds"])
    assert res.status_code == 201
    claim = res.json()
    claim_id = claim["claimId"]
    assert claim["status"] == "adjuster_review" and claim["version"] == 1

    detail = (await client.get(f"/v1/claims/{claim_id}", headers=h)).json()
    assert [e["evidenceId"] for e in detail["evidence"]] == [evidence_id]
    assert "fraud" not in str(detail).lower()

    res = await client.get(f"/v1/claims/{claim_id}/outcome", headers=h)
    assert res.status_code == 409 and res.json()["code"] == "CLAIM_NOT_RESOLVED"

    res = await client.post(f"/v1/adjuster/claims/{claim_id}/approve", headers=adj, json=APPROVAL)
    assert res.status_code == 200 and res.json()["status"] == "resolved"

    outcome = (await client.get(f"/v1/claims/{claim_id}/outcome", headers=h)).json()
    assert outcome["outcome"] == "approved"
    assert len(outcome["citedClauses"]) == 1 and len(outcome["nextSteps"]) == 1


@pytest.mark.asyncio
async def test_error_responses_are_problem_json(client, auth_headers_carrier_a_claimant):
    res = await client.get("/v1/policies")  # no token
    assert res.status_code == 401
    assert res.headers["content-type"].startswith("application/problem+json")
    assert set(res.json()) >= {"type", "title", "status", "code"}
    res = await client.get("/v1/claims/clm_missing", headers=auth_headers_carrier_a_claimant)
    assert res.status_code == 404 and "Traceback" not in res.text
