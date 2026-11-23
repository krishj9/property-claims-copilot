import pytest

from app.config import get_settings


@pytest.mark.asyncio
async def test_dev_token_authenticates_fixture_users_only(client):
    res = await client.post("/dev/token", json={"tenantId": "carrier_a", "actorId": "usr_a1_claimant"})
    assert res.status_code == 200
    data = res.json()
    assert data["role"] == "claimant" and data["tenantId"] == "carrier_a"
    ok = await client.get("/v1/policies", headers={"Authorization": f"Bearer {data['accessToken']}"})
    assert ok.status_code == 200 and ok.json()[0]["carrierId"] == "carrier_a"

    adj = (await client.post("/dev/token", json={"tenantId": "carrier_a", "actorId": "adj_a_staff"})).json()
    assert adj["role"] == "adjuster"

    # Role/tenant cannot be chosen by the caller: unknown or cross-tenant pairs get nothing.
    for body in (
        {"tenantId": "carrier_b", "actorId": "usr_a1_claimant"},
        {"tenantId": "carrier_a", "actorId": "root"},
    ):
        res = await client.post("/dev/token", json=body)
        assert res.status_code == 404


@pytest.mark.asyncio
async def test_dev_token_disabled_when_mock_oidc_off(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "mock_oidc", False)
    res = await client.post("/dev/token", json={"tenantId": "carrier_a", "actorId": "usr_a1_claimant"})
    assert res.status_code == 404
