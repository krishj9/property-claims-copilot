"""Local-development token minting (mock OIDC).

Not part of the mobile contract (specs/mobile.openapi.yaml). Disabled with 404 unless
MOCK_OIDC=true. Only users that exist in the authored carrier fixtures can obtain a token,
so tenant and role are never taken from the caller.
"""
import json
from pathlib import Path
from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel

from app.auth import ProblemException, create_dev_token
from app.config import get_settings

router = APIRouter(prefix="/dev", tags=["dev"])


class DevTokenRequest(BaseModel):
    tenantId: str
    actorId: str


def _find_user(tenant_id: str, actor_id: str) -> Optional[dict]:
    directory = Path(get_settings().fixtures_dir)
    if not directory.exists():
        return None
    for path in sorted(directory.glob("*.json")):
        data = json.loads(path.read_text())
        if data.get("tenant_id") != tenant_id:
            continue
        for user in data.get("users", []):
            if user.get("actor_id") == actor_id:
                return user
    return None


@router.post("/token")
async def mint_dev_token(payload: DevTokenRequest):
    if not get_settings().mock_oidc:
        raise ProblemException(status=404, code="NOT_FOUND", title="Not Found")
    user = _find_user(payload.tenantId, payload.actorId)
    if user is None:
        raise ProblemException(
            status=404, code="USER_NOT_FOUND", title="Unknown fixture user"
        )
    token = create_dev_token(
        tenant_id=payload.tenantId,
        actor_id=user["actor_id"],
        role=user["role"],
        email=user.get("email"),
    )
    return {
        "accessToken": token,
        "tenantId": payload.tenantId,
        "actorId": user["actor_id"],
        "role": user["role"],
        "name": user.get("name", user["actor_id"]),
        "email": user.get("email", ""),
    }
