import time
import jwt
from typing import Optional
from pydantic import BaseModel
from fastapi import Header, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from app.config import get_settings

security_bearer = HTTPBearer(auto_error=False)

class TenantContext(BaseModel):
    tenant_id: str
    actor_id: str
    role: str = "claimant"  # claimant, adjuster, partner
    email: Optional[str] = None

class ProblemException(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        title: str,
        detail: Optional[str] = None,
        headers: Optional[dict] = None,
    ):
        self.status = status
        self.code = code
        self.title = title
        self.detail = detail or title
        self.headers = headers or {}
        super().__init__(self.detail)

def create_dev_token(
    tenant_id: str,
    actor_id: str,
    role: str = "claimant",
    email: Optional[str] = None,
    expires_in_seconds: int = 3600,
) -> str:
    settings = get_settings()
    now = int(time.time())
    payload = {
        "sub": actor_id,
        "tenant_id": tenant_id,
        "role": role,
        "email": email,
        "iat": now,
        "exp": now + expires_in_seconds,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)

async def get_current_tenant_context(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_bearer),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> TenantContext:
    token: Optional[str] = None
    if credentials and credentials.scheme.lower() == "bearer":
        token = credentials.credentials
    elif authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ", 1)[1].strip()

    if not token:
        raise ProblemException(
            status=401,
            code="UNAUTHORIZED",
            title="Unauthorized",
            detail="Missing or malformed Authorization header with Bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )
        tenant_id = payload.get("tenant_id")
        actor_id = payload.get("sub")
        role = payload.get("role", "claimant")
        email = payload.get("email")

        if not tenant_id or not actor_id:
            raise ProblemException(
                status=401,
                code="INVALID_TOKEN",
                title="Invalid token",
                detail="Token must include tenant_id and sub",
            )
        return TenantContext(
            tenant_id=tenant_id,
            actor_id=actor_id,
            role=role,
            email=email,
        )
    except jwt.PyJWTError as e:
        raise ProblemException(
            status=401,
            code="UNAUTHORIZED",
            title="Invalid token",
            detail=str(e),
            headers={"WWW-Authenticate": "Bearer"},
        )

async def require_adjuster(
    ctx: TenantContext = Depends(get_current_tenant_context),
) -> TenantContext:
    if ctx.role != "adjuster":
        raise ProblemException(
            status=403,
            code="FORBIDDEN",
            title="Forbidden",
            detail="Adjuster role required for this action",
        )
    return ctx


async def require_partner(
    ctx: TenantContext = Depends(get_current_tenant_context),
) -> TenantContext:
    if ctx.role != "partner":
        raise ProblemException(
            status=403,
            code="FORBIDDEN",
            title="Forbidden",
            detail="Partner role required for this action",
        )
    return ctx
