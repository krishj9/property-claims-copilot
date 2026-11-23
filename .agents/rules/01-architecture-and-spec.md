# Rule: Architecture & Spec Alignment

- Treat `specs/master-spec.md` (v2.2) as the single source of truth.
- Keep **one reusable insurance capability layer** (policy retrieval, coverage analysis, fraud screening, evidence lookup). REST, MCP, and A2A adapters must call these shared services — never duplicate business logic.
- Use direct Python/LangGraph calls for internal workflow nodes. Do NOT introduce MCP or A2A between internal agents.
- Keep deterministic logic deterministic: authorization, schema validation, numeric triage checks, lifecycle transitions, and HITL routing must NOT be delegated to an LLM.
- Any contract change (OpenAPI, MCP, A2A, or `testID`) requires updating the spec file first and regenerating clients before merging.
