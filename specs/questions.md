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
