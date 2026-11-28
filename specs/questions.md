# Claims Copilot — Open Spec Questions & Decisions

Tracked per `.agents/skills/plan-phase/SKILL.md`. None of these block starting Gate 2 in deterministic mock/synthetic mode, but confirming them before live-model benchmarking is recommended.

---

## Gate 2 Open Questions

### Q2-01: Live LLM & Embedding Provider for Gate 2 Benchmarking
- **Spec Reference**: `specs/master-spec.md` §2 (mock model modes required), §12 (benchmark selected models; average measured model cost ≤ \$0.15/claim).
- **Proposed Default**: Implement `ModelProvider` with a deterministic offline `mock` mode (default in local dev & CI so `make test-gate2` runs with zero external API keys) and a pluggable `live` mode configurable via environment variables (`LLM_PROVIDER`, `LLM_MODEL`, `EMBEDDING_MODEL`).
- **Decision Needed**: Which live LLM/embedding provider (e.g., Gemini, OpenAI, Anthropic, or local Ollama) should be wired for optional live-model benchmarking in `G2-09`?

### Q2-02: Public Fraud Datasets (D4/D5) vs Authored Synthetic Fixtures (D11)
- **Spec Reference**: `specs/master-spec.md` §8 & §13 (every external dataset requires a Gate 0 license/schema/leakage audit before ingest; fallback to authored synthetic fixtures `D11` under project-controlled rights).
- **Proposed Default**: Use seeded authored synthetic datasets (`fixtures/fraud/carrier_a_claims.jsonl` and `carrier_b_claims.jsonl`) for `G2-05` so Gate 2 is 100% reproducible, license-clean, and free of leakage.
- **Decision Needed**: Do you want to keep `G2-05` strictly on authored synthetic `D11` fixtures for now, or run a Gate 0 `audit-dataset` pass on Kaggle `D4`/`D5` first?

---

## Gate 3 Open Questions

### Q3-01: MCP Transport Mode (Streamable HTTP vs `stdio`)
- **Spec Reference**: `specs/master-spec.md` §9 (MCP auth principal and tenant established at transport/server boundary; pin actual MCP protocol and SDK revision).
- **Proposed Default**: Pin official Python `mcp` SDK and mount an ASGI Streamable HTTP MCP server at `/mcp` on the FastAPI app (with Bearer JWT validation at the HTTP boundary), plus an optional `stdio` dev entrypoint for local MCP inspector testing.
- **Decision Needed**: Is ASGI Streamable HTTP mounted at `/mcp` sufficient for Gate 3, or do you also want a standalone `stdio` CLI script?

### Q3-02: A2A Protocol SDK Pinning (`a2a-sdk` vs Standards-Compliant JSON-RPC 2.0)
- **Spec Reference**: `specs/master-spec.md` §10 & `specs/a2a-partner-contract.json` (use standard SDK Agent Card, task lifecycle, and artifact transport for selected pinned protocol revision).
- **Proposed Default**: Attempt to pin the official `a2a-sdk` Python package during `G3-01`; if `a2a-sdk` has Python 3.14 / FastAPI dependency conflicts in `backend/.venv`, implement a thin, pinned A2A JSON-RPC 2.0 (`/.well-known/agent.json`, `tasks/send`, `tasks/get`, `tasks/cancel`) adapter strictly adhering to the A2A specification and `specs/a2a-partner-contract.json`.
- **Decision Needed**: Confirm whether this fallback rule is acceptable if `a2a-sdk` does not yet ship Python 3.14 wheels.

---

## Gate 4 Planned Scope Note (User Decision — 2026-11-28)
- **Local LLM / Gateway / Guardrails on 16GB Mac**: Wire `ModelProvider` to support local Ollama (`gemma3:4b` / `qwen2.5:7b` + 384-dim `bge-small-en-v1.5`) via LiteLLM Proxy and open-source guardrails (ProtectAI LLM Guard) as part of Gate 4 (keeping offline deterministic `mock` mode default for CI).
- **Cloud Deployment Posture**: Skip AWS; keep GCP Cloud Run + Model Armor optional and strictly locked down (`MOCK_OIDC=false`, Secret Manager, Cloud Run IAM/IAP, isolated project with billing cap).
