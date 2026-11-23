# Rule: Security, Tenancy & Prompt-Injection Defense

- **Tenant derivation**: Always derive `tenantId` and `actorId` from the server-validated OIDC JWT. Reject or ignore caller-supplied tenant IDs.
- **Scoped access**: Every database query, object-storage fetch, vector search, LangGraph checkpoint, idempotency record, and audit entry must filter by `tenantId`.
- **Untrusted input**: Wrap all claimant chat text, OCR output, and A2A partner report text in explicit untrusted-data delimiters. Constrain LLM outputs to Pydantic schemas and enforce per-agent tool allowlists.
- **User-safe boundary**: Never return fraud scores, Tier-2 reason codes, entity-graph matches, or internal error stacks in mobile API responses.
- **No unapproved endpoints**: MCP servers and A2A partners must come from an explicit allowlisted registry — never from LLM-generated URLs.
