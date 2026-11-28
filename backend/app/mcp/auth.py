from typing import Set, Dict
from app.auth import TenantContext, ProblemException, get_current_tenant_context

# Strict 4-tool allowlist per specs/mcp-tools.json
ALLOWED_MCP_TOOLS: Set[str] = {
    "get_policy_snapshot",
    "search_policy_clauses",
    "get_claim_evidence",
    "screen_claim_fraud",
}

# Per-tool RBAC matrix per specs/master-spec.md §9 and specs/mcp-tools.json
TOOL_ALLOWED_ROLES: Dict[str, Set[str]] = {
    "get_policy_snapshot": {"claimant", "adjuster"},
    "search_policy_clauses": {"claimant", "adjuster"},
    "get_claim_evidence": {"claimant", "adjuster", "partner"},
    "screen_claim_fraud": {"adjuster"},  # Internal-only: partner & claimant strictly denied
}


async def authenticate_mcp_token(authorization_header: str | None) -> TenantContext:
    """Validate Bearer JWT at the MCP transport/server boundary.
    Always derives tenant_id, actor_id, and role server-side."""
    return await get_current_tenant_context(credentials=None, authorization=authorization_header)


def authorize_mcp_tool(ctx: TenantContext, tool_name: str) -> None:
    """Enforce explicit tool allowlist and role-based access control."""
    if tool_name not in ALLOWED_MCP_TOOLS:
        raise ProblemException(
            status=403,
            code="MCP_TOOL_NOT_ALLOWLISTED",
            title="Tool Not Allowlisted",
            detail=f"MCP tool '{tool_name}' is not in the explicit allowlist",
        )
    allowed_roles = TOOL_ALLOWED_ROLES.get(tool_name, set())
    if ctx.role not in allowed_roles:
        raise ProblemException(
            status=403,
            code="MCP_TOOL_FORBIDDEN",
            title="Tool Access Forbidden",
            detail=f"Role '{ctx.role}' is not authorized to invoke '{tool_name}'",
        )
