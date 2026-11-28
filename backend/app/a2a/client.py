from typing import Any, Dict, Optional
import httpx

from app.auth import ProblemException
from app.services.partner_registry import PartnerRegistryService


class A2AClient:
    """Allowlisted A2A JSON-RPC 2.0 client. Never accepts arbitrary LLM-generated URLs."""

    def __init__(self, transport: Optional[httpx.AsyncBaseTransport] = None):
        self._transport = transport

    def _client(self, timeout_seconds: int = 120) -> httpx.AsyncClient:
        if self._transport is not None:
            return httpx.AsyncClient(transport=self._transport, timeout=float(timeout_seconds))
        return httpx.AsyncClient(timeout=float(timeout_seconds))

    async def fetch_agent_card(self, partner_id: str, tenant_id: str) -> Dict[str, Any]:
        partner = PartnerRegistryService.get_allowlisted_partner(partner_id, tenant_id)
        url = f"{partner['base_url'].rstrip('/')}{partner['agent_card_path']}"
        async with self._client(partner.get("timeout_seconds", 120)) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                raise ProblemException(
                    status=502,
                    code="A2A_AGENT_CARD_UNAVAILABLE",
                    title="Partner Agent Card Unavailable",
                    detail=f"Failed to fetch Agent Card from allowlisted partner '{partner_id}'",
                )
            return resp.json()

    async def _rpc(
        self,
        partner_id: str,
        tenant_id: str,
        method: str,
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        partner = PartnerRegistryService.get_allowlisted_partner(partner_id, tenant_id)
        url = f"{partner['base_url'].rstrip('/')}{partner['rpc_path']}"
        body = {"jsonrpc": "2.0", "id": "1", "method": method, "params": params}
        async with self._client(partner.get("timeout_seconds", 120)) as client:
            resp = await client.post(url, json=body)
            if resp.status_code != 200:
                raise ProblemException(
                    status=502,
                    code="A2A_TRANSPORT_ERROR",
                    title="A2A Transport Error",
                    detail=f"Partner '{partner_id}' returned HTTP {resp.status_code}",
                )
            data = resp.json()
            if "error" in data:
                raise ProblemException(
                    status=502,
                    code="A2A_RPC_ERROR",
                    title="A2A Partner Error",
                    detail=str(data["error"]),
                )
            return data["result"]

    async def send_task(
        self,
        partner_id: str,
        tenant_id: str,
        request_payload: Dict[str, Any],
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return await self._rpc(
            partner_id,
            tenant_id,
            "tasks/send",
            {"skill": "inspect_property_evidence", "input": request_payload, "metadata": metadata or {}},
        )

    async def get_task(
        self,
        partner_id: str,
        tenant_id: str,
        partner_task_id: str,
        extra_params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        params = {"id": partner_task_id}
        if extra_params:
            params.update(extra_params)
        return await self._rpc(partner_id, tenant_id, "tasks/get", params)

    async def cancel_task(self, partner_id: str, tenant_id: str, partner_task_id: str) -> Dict[str, Any]:
        return await self._rpc(partner_id, tenant_id, "tasks/cancel", {"id": partner_task_id})
