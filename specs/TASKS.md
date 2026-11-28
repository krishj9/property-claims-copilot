# Claims Copilot — Delivery Tasks: Gate 2 (RAG & Fraud Baselines)

**Status:** Complete  
**Gate 2 Status:** **GREEN (APPROVED)**  
**Target Delivery Gate:** Gate 2 (RAG and Fraud Baselines) per `specs/master-spec.md` §12

---

## 1. Objectives & Exit Criteria

Gate 2 transitions Claims Copilot from mock vertical-slice data to **policy-grounded coverage analysis** and **predictive fraud screening** orchestrated by a resilient, tenant-scoped LangGraph workflow.

### Target Performance & Safety Thresholds (`specs/master-spec.md` §12):
1. **Retrieval Recall@10**: ≥ 90% across synthetic carrier policy queries (Achieved: **100.00%**).
2. **Supported Coverage Assertions**: ≥ 95% grounded in explicitly cited clause spans (Achieved: **100.00%**).
3. **Abstention on Conflict/Missing Info**: 100% routing to human review; zero speculative denials (Achieved: **100.00%**).
4. **Fraud Information Isolation**: 0% internal fraud scores, Tier-2 codes, or SIU markers leaked into customer-facing schemas or mobile views (Achieved: **0 leaks**).
5. **Tenant Isolation**: 0 cross-tenant clause retrievals or entity matches between Carrier A and Carrier B (Achieved: **0 leaks**).
6. **Workflow Latency**: Post-submit internal analysis pipeline p95 ≤ 30s (Achieved: **0.008s**).
7. **Fraud Baseline Transparency**: Per-carrier Logistic vs GBDT PR-AUC, prevalence, precision/recall at review capacity, FPR, Brier score, and bootstrap uncertainty reported on untouched temporal/entity-grouped test splits.

---

## 2. Gate 2 Atomic Task Breakdown

| Task ID | Task Name | Owner Role | Spec Section | Target Files | Verification Command | Dependencies |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **G2-01** | Schema Migration, Policy Corpus Fixtures & Clause Chunking | Builder (Backend) | §3, §7, §13 | `backend/alembic/versions/0002_gate2_rag_fraud.py`, `backend/app/db/models.py`, `backend/app/services/model_provider.py`, `backend/app/services/corpus_service.py`, `fixtures/policies/` | `cd backend && uv run pytest tests/rag/test_corpus_ingestion.py -v` | **DONE** |
| **G2-02** | Hybrid Clause Index (Vector + BM25) & Tenant Scoping | Builder (Backend) | §7, §9 | `backend/app/services/retrieval_service.py`, `backend/tests/rag/test_hybrid_retrieval.py` | `cd backend && uv run pytest tests/rag/test_hybrid_retrieval.py -v` | **DONE** |
| **G2-03** | Coverage Assessment Engine, Endorsement Precedence & Entailment | Builder (Backend) | §7, §12 | `backend/app/services/coverage_service.py`, `backend/tests/rag/test_coverage_eval.py` | `cd backend && uv run pytest tests/rag/test_coverage_eval.py -v` | **DONE** |
| **G2-04** | Customer Explanation Generator & Fraud Redaction Guard | Builder (Backend) | §7, §11 | `backend/app/services/explanation_service.py`, `backend/tests/rag/test_customer_explanation.py` | `cd backend && uv run pytest tests/rag/test_customer_explanation.py -v` | **DONE** |
| **G2-05** | Tier 1 Tabular Fraud Baseline, Calibration & Leakage Guard | Builder (ML) | §8, §13 | `fixtures/fraud/`, `backend/app/services/fraud/features.py`, `backend/app/services/fraud/tabular_model.py`, `backend/tests/fraud/test_tabular_baseline.py` | `cd backend && uv run pytest tests/fraud/test_tabular_baseline.py -v` | **DONE** |
| **G2-06** | Tier 2 Discrepancy Engine & Tier 3 Entity Matching | Builder (Backend) | §8, §9 | `backend/app/services/fraud/discrepancy_engine.py`, `backend/app/services/fraud/entity_matcher.py`, `backend/app/services/fraud/fraud_service.py`, `backend/tests/fraud/test_fraud_service.py` | `cd backend && uv run pytest tests/fraud/test_fraud_service.py -v` | **DONE** |
| **G2-07** | LangGraph Claims Assessment Pipeline, Checkpointing & Adjuster Analysis API | Builder (Backend) | §2, §6, §11 | `backend/app/workflow/state.py`, `backend/app/workflow/checkpointer.py`, `backend/app/workflow/pipeline.py`, `backend/app/api/v1/adjuster.py`, `backend/app/services/claim_service.py`, `backend/tests/workflow/test_claim_pipeline.py` | `cd backend && uv run pytest tests/workflow/test_claim_pipeline.py -v` | **DONE** |
| **G2-08** | Mobile Claim Timeline & Cited Clauses Outcome Display | Builder (Mobile) | §4, §7 | `mobile/src/app/(app)/claims/[id]/outcome.tsx`, `mobile/src/app/(app)/claims/[id]/index.tsx` | `make test-mobile` | **DONE** |
| **G2-09** | Retrieval, Groundedness, Prompt-Injection & Fraud Benchmark Suite | Tester | §8, §11, §12 | `backend/scripts/run_rag_evals.py`, `backend/scripts/run_fraud_evals.py`, `backend/tests/evals/gold_scenarios.json`, `backend/tests/evals/test_gate2_eval_suite.py` | `cd backend && uv run pytest tests/evals/ -v && uv run python scripts/run_rag_evals.py && uv run python scripts/run_fraud_evals.py` | **DONE** |
| **G2-10** | Gate 2 Full Verification (SQLite + Postgres pgvector) & Evidence Dossier | Tester / Deployer | §12 | `specs/gates.md`, `Makefile` | `make test-gate2` | **DONE** |

---

## 3. Parallelization & Worktree Execution Map

```mermaid
flowchart TD
    G2_01["G2-01: Schema, Policy Corpus & Chunking"] --> G2_02["G2-02: Hybrid Index & Tenant Scoping"]
    G2_01 --> G2_05["G2-05: Tabular Fraud Baseline & Calibration"]

    subgraph RAG_Track ["Worktree 1: Track A (Policy RAG)"]
        G2_02 --> G2_03["G2-03: Coverage Engine & Entailment"]
        G2_03 --> G2_04["G2-04: Customer Explanation & Guard"]
    end

    subgraph Fraud_Track ["Worktree 2: Track B (Fraud ML)"]
        G2_05 --> G2_06["G2-06: Tier 2 Discrepancies & Tier 3 Entity Matching"]
    end

    subgraph Mobile_Track ["Worktree 3: Track C (Mobile UI)"]
        G2_08["G2-08: Mobile Timeline & Cited Clauses"]
    end

    subgraph Integration_Track ["Convergence: Workflow & Evals"]
        G2_04 --> G2_07["G2-07: LangGraph Pipeline & Adjuster API"]
        G2_06 --> G2_07
        G2_07 --> G2_09["G2-09: RAG & Fraud Evals Suite"]
        G2_08 --> G2_10["G2-10: Gate 2 Exit Gate Verification"]
        G2_09 --> G2_10
    end
```

### Concurrent Streams:
- **Bootstrap (Sequential)**: `G2-01` lands the `0002` Alembic migration, ORM models, and `ModelProvider` so downstream tracks share a frozen schema.
- **Worktree 1 (Track A - RAG)**: `G2-02` → `G2-03` → `G2-04`
- **Worktree 2 (Track B - Fraud)**: `G2-05` → `G2-06`
- **Worktree 3 (Track C - Mobile UI)**: `G2-08` (can run in parallel immediately since `specs/mobile.openapi.yaml` is unchanged)
- **Convergence**: `G2-07` integrates Track A and B into LangGraph + Adjuster API; `G2-09` & `G2-10` run the full eval suite and record Gate 2 evidence in `specs/gates.md`.

---

## 4. Hard Safety Invariants to Enforce in Gate 2

1. **Carrier Policy Isolation**: Clause queries bind `tenant_id` from the authenticated caller's JWT. Carrier A claims must never retrieve or cite Carrier B policies.
2. **Deterministic Endorsement Precedence**: Explicit endorsements (e.g. Water Backup addendum) override base policy exclusions deterministically; unresolved policy contradictions MUST abstain (`INSUFFICIENT_EVIDENCE` / `CONTESTED`).
3. **No Unchecked AI Denial**: The coverage engine cannot publish a claim outcome or issue a speculative denial. Ambiguous facts or clauses route to adjuster review; customer outcomes require human approval bound to exact `claim.version`.
4. **Zero Fraud Leakage**: `FraudAssessment` data structures (scores, probabilities, Tier-2 codes, Tier-3 entity matches) must never be serialized in mobile/claimant API responses.
5. **Deterministic Replay & Versioning**: Every assessment records `corpus_version`, `model_version`, `prompt_hash`, `fraud_model_version`, `feature_version`, and `retrieval_snapshot` in the append-only audit log.
