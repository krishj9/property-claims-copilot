import pytest

from tests.helpers import APPROVAL, JPEG, advance, create_session, key, ready_session, sha, submit, upload


@pytest.mark.asyncio
async def test_cross_tenant_isolation(
    client,
    auth_headers_carrier_a_claimant,
    auth_headers_carrier_a_adjuster,
    auth_headers_carrier_b_claimant,
    auth_headers_carrier_b_adjuster,
):
    a, b = auth_headers_carrier_a_claimant, auth_headers_carrier_b_claimant

    pa = (await client.get("/v1/policies", headers=a)).json()
    pb = (await client.get("/v1/policies", headers=b)).json()
    assert {p["carrierId"] for p in pa} == {"carrier_a"} and {p["carrierId"] for p in pb} == {"carrier_b"}
    assert {p["policyId"] for p in pa}.isdisjoint({p["policyId"] for p in pb})

    # B cannot bind A's policy.
    res = await create_session(client, b, "POL-A-HO3-001")
    assert res.status_code == 404 and res.json()["code"] == "POLICY_NOT_FOUND"

    sid, rev, evidence_id = await ready_session(client, a)

    assert (await client.get(f"/v1/sessions/{sid}", headers=b)).status_code == 404
    assert (await advance(client, b, sid, turn="tb")).status_code == 404
    assert (await upload(client, b, sid, content=JPEG + b"b")).status_code == 404
    assert (await client.get(f"/v1/sessions/{sid}/evidence/{evidence_id}", headers=b)).status_code == 404
    assert (await client.get(f"/v1/sessions/{sid}/stream", headers=b)).status_code == 404
    assert (await submit(client, b, sid, rev, [evidence_id])).status_code == 404

    claim_id = (await submit(client, a, sid, rev, [evidence_id])).json()["claimId"]
    base = f"/v1/claims/{claim_id}"
    for path in ("", "/outcome", "/requests", f"/evidence/{evidence_id}"):
        assert (await client.get(base + path, headers=b)).status_code == 404, path
    assert (await client.get("/v1/claims", headers=b)).json()["items"] == []
    assert (await client.get(f"/v1/claims?sessionId={sid}", headers=b)).json()["items"] == []
    assert (await client.get(base, headers=auth_headers_carrier_b_adjuster)).status_code == 404

    # B's adjuster cannot approve; A's adjuster can.
    url = f"/v1/adjuster/claims/{claim_id}/approve"
    assert (await client.post(url, headers=auth_headers_carrier_b_adjuster, json=APPROVAL)).status_code == 404
    assert (await client.post(url, headers=auth_headers_carrier_a_adjuster, json=APPROVAL)).status_code == 200

    # Idempotency keys are scoped per tenant+actor: B reusing A's key does not replay A's response.
    shared = key("shared")
    ra = await create_session(client, a, idem=shared)
    rb = await create_session(client, b, "POL-B-HO3-002", idem=shared)
    assert ra.status_code == rb.status_code == 201
    assert ra.json()["sessionId"] != rb.json()["sessionId"]


@pytest.mark.asyncio
async def test_tenant_comes_only_from_token(client, auth_headers_carrier_a_claimant):
    # Caller-supplied tenant hints are ignored.
    res = await client.get(
        "/v1/policies?tenant_id=carrier_b",
        headers={**auth_headers_carrier_a_claimant, "X-Tenant-Id": "carrier_b"},
    )
    assert {p["carrierId"] for p in res.json()} == {"carrier_a"}
    # Forged / wrong-secret token is rejected.
    import jwt as pyjwt
    forged = pyjwt.encode({"sub": "x", "tenant_id": "carrier_b", "role": "adjuster"}, "wrong", algorithm="HS256")
    res = await client.get("/v1/policies", headers={"Authorization": f"Bearer {forged}"})
    assert res.status_code == 401
