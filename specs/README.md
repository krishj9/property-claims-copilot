# Claims Copilot v2.2 synchronized design bundle
Files: master-spec.md; mobile-ux.md; mobile.openapi.yaml; mcp-tools.json; a2a-partner-contract.json.
Read in that order. The master includes evidence ownership, whole-file retries, atomic idempotency, two-carrier isolation, MCP tools and one simulated A2A inspection partner.
Important correction: prior replay code and dataset/license/version claims are not adopted without verification. All customer outcomes require human approval in this baseline. Public data candidates remain gated on audit.
MCP/A2A files are application contracts, not runnable protocol servers or a validated Agent Card. Pin compatible protocol/SDK versions and generate actual wire metadata during implementation. Mobile OpenAPI excludes adjuster/admin APIs.
Validation performed for this download is recorded in validation.json. No mobile code, live model calls, SDK interoperability, external dataset download, or TypeScript generation has been run. Do not describe this bundle as production-ready.
Suggested next gate: validate full OpenAPI with your selected validator, generate TS client, implement mock-model evidence→submission→human-approval vertical slice, then add MCP/A2A adapters.
Protocol references: https://modelcontextprotocol.io/ ; https://a2a-protocol.org/latest/specification/ . These references are provided for implementation; not freshly verified during bundle generation.
