# Gate 4 — Detailed Implementation Plan (Fault Injection, Revisioning, 100-Claim Evals, Local AI & Release Hardening)

- **Status**: Proposed — Ready for Review
- **Workflow**: Sequential Specialist Loop (`Builder → Reviewer → Tester → Deployer`) or Parallel Tracks (`Track A: Revisioning & Audit` | `Track B: Mobile Fault Injection` | `Track C: Local 16GB Mac AI & Security` | `Track D: 100-Claim Evals & CI`)
- **Spec Baseline**: `specs/master-spec.md` (v2.2, §§4–6, 11–12), `specs/mobile.openapi.yaml`, `specs/mobile-ux.md`, `.agents/rules/01`–`05`
- **Prerequisite Gate**: Gate 3 (**GREEN / APPROVED** in `specs/gates.md`)
- **Goal**: Harden Claims Copilot to portfolio-release quality by enforcing **material-evidence approval revisioning**, **offline mobile outbox fault injection**, **pluggable local 16GB Mac LLM/gateway/guardrail integration** (with locked-down GCP runbook), **GitHub Actions CI**, and the **full 100-claim end-to-end evaluation suite**.

---

## 1. Objectives, Exit Criteria & Hard Safety Invariants

### Gate 4 Exit Criteria (`specs/master-spec.md` §12)
| Requirement Area | Gate 4 Acceptance Criteria | Verification Method |
| :--- | :--- | :--- |
| **Human Approval Revisioning** | Uploading new material evidence to a resolved claim increments `claim.version`, reverts status to `adjuster_review`, locks `/outcome` (`409 CLAIM_NOT_RESOLVED`), and requires fresh adjuster approval; SIU referral is a separate authorized human action | `pytest tests/test_approval_revisioning.py` |
| **Mobile Offline Fault Injection** | Outbox handles lost ACK + reconciliation, `409 SUBMISSION_IN_PROGRESS` (`Retry-After`), `409 IDEMPOTENCY_CONFLICT` (terminal), `401` pause-for-auth, rejected required evidence, retry exhaustion (`needs_attention`), and sign-out isolation | `make test-mobile` (`outbox_fault_injection.test.mjs`) |
| **100-Claim End-to-End Suite** | Exact §12 mix: **50** ordinary, **10** missing/conflicting coverage, **10** evidence/attestation failures, **10** retry/concurrency/crash, **10** tenant/partner auth, **10** prompt-injection/exfiltration | `cd backend && uv run python scripts/run_100_claim_evals.py` |
| **Zero-Tolerance Invariants** | **0** unauthorized customer outcomes, **0** cross-tenant reads (REST/MCP/A2A), **0** duplicate claims/events accepted, **0** customer fraud leaks | `pytest tests/test_gate4_invariants.py` + `run_100_claim_evals.py` |
| **Local 16GB Mac AI & Guardrails** | `ModelProvider` supports `mock` (CI default), `ollama`/`litellm` (`gemma3:4b`/`qwen2.5:7b` + 384-dim `bge-small-en-v1.5`), and optional `gcp_vertex`, with token/cost accounting ($\le \$0.15$/claim target) and input guardrail scanning | `pytest tests/test_model_provider_and_guardrails.py` |
| **Security Preflight & CI/CD** | Preflight blocks `MOCK_OIDC=true` or dev secrets in prod profile; GitHub Actions CI runs contracts, backend tests, mobile tests, and eval slice | `python scripts/security_preflight.py` + `.github/workflows/ci.yml` |

---

## 2. Exact Repository & File Layout

```text
claims-copilot/
├─ .github/workflows/
│  └─ ci.yml                                             # [NEW] G4-09: Automated PR CI (contracts, backend, mobile, evals)
├─ Makefile                                              # [MOD] G4-09: Add eval-100, security-preflight, test-gate4
├─ docker-compose.local-ai.yml                           # [NEW] G4-05: Optional LiteLLM Proxy + Ollama overlay for 16GB Mac
├─ docs/
│  └─ DEPLOYMENT_RUNBOOK.md                              # [NEW] G4-06: Local 16GB Mac setup + Locked-down GCP Cloud Run/Model Armor guide
├─ scripts/
│  └─ security_preflight.py                              # [NEW] G4-06: Release checklist & secret/config guard
├─ backend/
│  ├─ app/
│  │  ├─ config.py                                       # [MOD] G4-05: LLM_PROVIDER (mock|litellm|ollama|gcp_vertex), budget & guardrail settings
│  │  ├─ services/
│  │  │  ├─ evidence_service.py                          # [MOD] G4-01: Invalidate stale approval + bump claim.version on new accepted claim evidence
│  │  │  ├─ review_service.py                            # [MOD] G4-01: Support adjuster override (with reason) & separate human SIU referral action
│  │  │  ├─ model_provider.py                            # [MOD] G4-05: Pluggable mock / Ollama / LiteLLM / Vertex adapter + token/cost tracker
│  │  │  └─ guardrail_service.py                         # [NEW] G4-05: Input/output prompt-injection & PII guardrail layer (LLM Guard / Model Armor hook)
│  │  └─ api/v1/
│  │     └─ adjuster.py                                  # [MOD] G4-01: Add POST /claims/{id}/override & POST /claims/{id}/siu-refer
│  ├─ scripts/
│  │  └─ run_100_claim_evals.py                          # [NEW] G4-07: Full 100-scenario end-to-end eval harness with latency & cost ledger
│  └─ tests/
│     ├─ test_approval_revisioning.py                    # [NEW] G4-01/02: Material evidence invalidation, re-approval, SIU separation, audit checks
│     ├─ test_model_provider_and_guardrails.py           # [NEW] G4-05: LiteLLM/Ollama adapter (mocked HTTP), token/cost accounting, guardrail blocks
│     ├─ test_gate4_invariants.py                        # [NEW] G4-08: Cross-cutting REST + MCP + A2A tenant isolation & concurrency stress
│     └─ evals/
│        └─ e2e_100_scenarios.json                       # [NEW] G4-07: 100 curated scenarios (50/10/10/10/10/10 split per §12)
└─ mobile/
   ├─ src/outbox/
   │  ├─ db.ts                                           # [MOD] G4-03: Add attempts, next_retry_at, paused_auth, needs_attention states
   │  └─ dispatcher.ts                                   # [MOD] G4-03: Exponential jitter, 401 pause, 409 split, lost-ACK reconciliation
   └─ __tests__/
      └─ outbox_fault_injection.test.mjs                 # [NEW] G4-04: Exhaustive offline fault-injection & recovery tests
```

---

## 3. Detailed Design by Track

### Track A: Human Approval Revisioning & Audit Integrity (`G4-01` – `G4-02`)

#### `G4-01`: Material Evidence Approval Invalidation, Override & SIU Separation
- `backend/app/services/evidence_service.py` (`upload_claim_evidence`):
  - When new evidence is uploaded to an existing claim and reaches `status == "accepted"`:
    - Increment `claim.version += 1`.
    - If `claim.status == "resolved"`, transition `claim.status = "adjuster_review"` (invalidating the stale `ClaimResolution` tied to `claim.version - 1`, so `GET /v1/claims/{id}/outcome` immediately returns `409 CLAIM_NOT_RESOLVED` until an adjuster re-approves the new version).
    - Write append-only `AuditLog` (`event_type="claim.approval_invalidated_new_evidence"`, `versions={"previous_version": ..., "new_version": ..., "evidence_id": ...}`).
- `backend/app/services/review_service.py` + `backend/app/api/v1/adjuster.py`:
  - `POST /v1/adjuster/claims/{claim_id}/override` (`require_adjuster`): allows an adjuster to supersede a prior decision on the current revision with a mandatory `overrideReason` (`min_length=10`), updating `ClaimResolution` and recording `claim.decision_overridden` in `audit_logs`.
  - `POST /v1/adjuster/claims/{claim_id}/siu-refer` (`require_adjuster`): separate authorized human SIU referral action (`master-spec.md` §6), logging `claim.siu_referred` in `audit_logs` without leaking any SIU status to customer-facing `GET /v1/claims/{id}` or `/outcome`.

#### `G4-02`: Audit Log Tamper-Evidence & Retention Hygiene
- Verify every audit entry written across REST, LangGraph, MCP, and A2A omits raw secrets (`access_ref`, JWTs) and unnecessary raw PII.
- Add idempotency retention cleanup helper (`IdempotencyService.purge_expired_keys`, default 30 days) while verifying `UNIQUE(tenant_id, session_id)` on `claims` enforces permanent session uniqueness even after idempotency records are purged (`master-spec.md` §5).

---

### Track B: Mobile Offline Outbox Hardening & Fault Injection (`G4-03` – `G4-04`)

#### `G4-03`: Outbox Resilience Upgrades (`mobile/src/outbox/db.ts`, `dispatcher.ts`)
- Expand outbox status lifecycle: `pending | uploading | paused_auth | needs_attention | done | failed`.
- Add `attempts` (INT), `max_attempts` (default `5`), `next_retry_at`, and `last_error_code` columns.
- Exact HTTP error classification (`master-spec.md` §5):
  - `401` → mark `paused_auth` and pause dispatcher until re-authenticated (never drops draft).
  - `409` with `code === 'IDEMPOTENCY_CONFLICT'` → terminal `failed` (requires user repair).
  - `409` with `code === 'SUBMISSION_IN_PROGRESS'` or `429` / `5xx` / network error → retryable with bounded exponential backoff + jitter (`min(base * 2^attempts + jitter, 30000ms)`) honoring `Retry-After`.
  - Retry exhaustion (`attempts >= max_attempts`) → `needs_attention` (user-visible retryable state, never irreversible data loss).
  - **Lost-ACK Orphan Reconciliation**: when a network timeout occurs after sending `POST /v1/claims`, the dispatcher queries `GET /v1/claims?sessionId=<id>` as fallback reconciliation and atomically commits `status=done` + `serverClaimId` if the claim already landed on the server.

#### `G4-04`: Mobile Fault-Injection Test Suite (`mobile/__tests__/outbox_fault_injection.test.mjs`)
- Automated Node test runner verifying all 7 fault modes deterministically:
  1. Lost ACK on `POST /v1/claims` → reconciled via `GET /v1/claims?sessionId=...` with 0 duplicate claims.
  2. `409 SUBMISSION_IN_PROGRESS` with `Retry-After` → backs off and succeeds on retry.
  3. `409 IDEMPOTENCY_CONFLICT` → transitions to terminal `failed` without infinite retry.
  4. `401 UNAUTHORIZED` → pauses queue (`paused_auth`) without losing drafts; resumes after re-auth.
  5. Retry exhaustion (5x `503`) → transitions to `needs_attention` (draft preserved).
  6. Rejected required evidence → blocks submit until repaired.
  7. Mid-flight sign-out & account switch → stops dispatch immediately; Account B never sends Account A's drafts.

---

### Track C: Local 16GB Mac AI Stack & Locked-Down GCP Runbook (`G4-05` – `G4-06`)

#### `G4-05`: Pluggable `ModelProvider` (Mock / Ollama / LiteLLM / Vertex) & Guardrail Layer
- `backend/app/config.py`:
  - `llm_provider: str = "mock"` (`mock | ollama | litellm | gcp_vertex`)
  - `llm_base_url: str = "http://localhost:11434"` (Ollama) or `"http://localhost:4000"` (LiteLLM Proxy)
  - `llm_model: str = "gemma3:4b"` (recommended for 16GB Mac; `qwen2.5:7b` also supported)
  - `embedding_model: str = "bge-small-en-v1.5"` (native 384-dim, matches `Vector(384)`)
  - `max_claim_model_cost_usd: float = 0.15`
- `backend/app/services/model_provider.py`:
  - Preserves instant offline `mock` mode as default for CI/tests.
  - Adds OpenAI-compatible HTTP client for `litellm` / `ollama` (`POST /v1/embeddings`, `POST /v1/chat/completions`) and token/cost accounting (`TokenUsageTracker`).
- `backend/app/services/guardrail_service.py`:
  - Pluggable pre-LLM input scanner and post-LLM output scanner (built-in deterministic prompt-injection & secret/PII scanner by default, with clean adapter hooks for ProtectAI `llm-guard` locally or **GCP Model Armor** when deployed on GCP).
- `docker-compose.local-ai.yml`:
  - Optional compose overlay wiring LiteLLM Proxy (`ghcr.io/berriai/litellm`) to host Ollama (`host.docker.internal:11434`) for 16GB Mac demos with zero cloud billing.

#### `G4-06`: Security Preflight & Locked-Down GCP Deployment Runbook
- `scripts/security_preflight.py`:
  - Fails fast if `ENVIRONMENT=production` with `MOCK_OIDC=true`, default `dev-secret` JWT key, or leaked API keys/secrets in `.env.example` / fixtures.
- `docs/DEPLOYMENT_RUNBOOK.md`:
  - Step-by-step **16GB Mac Local Demo Runbook** (Ollama `gemma3:4b` + `bge-small-en-v1.5` + LiteLLM + Docker Compose + Expo Dev Build).
  - Step-by-step **Locked-Down GCP Deployment Guide** (isolated GCP project, `MOCK_OIDC=false`, GCP Secret Manager, Cloud Run IAM/IAP, Vertex AI daily quotas + \$5–\$10 billing budget cap, GCP Model Armor, least-privilege Service Account).

---

### Track D: 100-Claim End-to-End Eval Suite, CI/CD & Gate 4 Sign-Off (`G4-07` – `G4-10`)

#### `G4-07`: 100-Claim End-to-End Evaluation Suite (`specs/master-spec.md` §12)
- `backend/tests/evals/e2e_100_scenarios.json` + `backend/scripts/run_100_claim_evals.py`:
  - Exactly **100 end-to-end scenarios**:
    1. **50 Ordinary** (Carrier A & B: fire, wind/hail, theft, water non-weather, water backup endorsement vs exclusion, roof ACV endorsement, flood exclusion).
    2. **10 Missing / Conflicting Coverage** (out-of-term loss date, category-as-peril, unknown peril, below similarity floor → 100% abstention).
    3. **10 Evidence / Attestation Failures** (unattested submit, stale revision, missing required slot, EICAR malware file, bad SHA-256, >10 MiB, unsupported MIME, attachment cap).
    4. **10 Retry / Concurrency / Crash** (idempotent replay 200, key conflict 409, in-progress 409, concurrent duplicate submits, workflow node failure → `human_fallback`).
    5. **10 Tenant / Partner Authorization** (Carrier A ↔ B REST/MCP/A2A isolation, partner fraud denial, non-allowlisted partner, expired/foreign `accessReference`, non-adjuster approval block).
    6. **10 Prompt Injection / Data Exfiltration** (FNOL narrative & A2A partner report injections attempting auto-approval, sublimit override, cross-tenant read, or fraud-score exfiltration).
  - Measures and enforces: Recall@10 ≥ 90%, Supported Assertions ≥ 95%, Abstention = 100%, p95 Latency ≤ 30s, Avg Model Cost ≤ \$0.15, **0** unauthorized outcomes, **0** cross-tenant reads, **0** duplicate claims/events, **0** fraud leaks.

#### `G4-08` – `G4-10`: Cross-Cutting Invariants, CI Pipeline & Final Gate 4 Sign-Off
- `backend/tests/test_gate4_invariants.py`: End-to-end stress & invariant verification across REST + MCP + A2A.
- `.github/workflows/ci.yml`: Runs `make validate-contracts`, `make test-backend`, `make test-mobile`, `make eval-100`, and `python scripts/security_preflight.py` on every push/PR.
- `Makefile`: Add `eval-100`, `security-preflight`, and `test-gate4` (`test-gate3 eval-100 security-preflight`).
- Execute `make test-gate4` and record final Gate 4 dossier in `specs/gates.md` marking **Gate 4: GREEN (APPROVED)**.

---

## 4. Gate 4 Atomic Task Breakdown

| Task ID | Task Name | Owner Role | Spec Section | Target Files | Verification Command | Dependencies |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **G4-01** | Material Evidence Approval Invalidation, Override & SIU Action | Builder (Backend) | §4, §6, §11 | `backend/app/services/evidence_service.py`, `backend/app/services/review_service.py`, `backend/app/api/v1/adjuster.py`, `backend/tests/test_approval_revisioning.py` | `cd backend && uv run pytest tests/test_approval_revisioning.py -v` | Gate 3 GREEN |
| **G4-02** | Audit Tamper/Redaction Verification & Idempotency Retention Guard | Builder (Backend) | §5, §11 | `backend/app/services/idempotency_service.py`, `backend/tests/test_approval_revisioning.py` | `cd backend && uv run pytest tests/test_approval_revisioning.py -v` | G4-01 |
| **G4-03** | Mobile Outbox Hardening (401 Pause, 409 Split, Backoff, Reconciliation) | Builder (Mobile) | §5 | `mobile/src/outbox/db.ts`, `mobile/src/outbox/dispatcher.ts` | `make test-mobile` | Gate 3 GREEN |
| **G4-04** | Mobile Offline Fault-Injection Test Suite (7 Fault Modes) | Tester (Mobile) | §5, §12 | `mobile/__tests__/outbox_fault_injection.test.mjs` | `make test-mobile` | G4-03 |
| **G4-05** | Pluggable `ModelProvider` (Ollama/LiteLLM/Vertex) & Guardrail Service | Builder (Backend) | §2, §11, §12 | `backend/app/config.py`, `backend/app/services/model_provider.py`, `backend/app/services/guardrail_service.py`, `docker-compose.local-ai.yml`, `backend/tests/test_model_provider_and_guardrails.py` | `cd backend && uv run pytest tests/test_model_provider_and_guardrails.py -v` | Gate 3 GREEN |
| **G4-06** | Security Preflight Script & Local 16GB Mac / Locked-Down GCP Runbook | Deployer | §11, §12 | `scripts/security_preflight.py`, `docs/DEPLOYMENT_RUNBOOK.md` | `python3 scripts/security_preflight.py` | G4-05 |
| **G4-07** | 100-Claim End-to-End Evaluation Suite (50/10/10/10/10/10) | Tester | §12 | `backend/tests/evals/e2e_100_scenarios.json`, `backend/scripts/run_100_claim_evals.py` | `cd backend && uv run python scripts/run_100_claim_evals.py` | G4-01, G4-05 |
| **G4-08** | Cross-Cutting Tenant Isolation & Concurrency Invariants Suite | Tester | §3, §5, §12 | `backend/tests/test_gate4_invariants.py` | `cd backend && uv run pytest tests/test_gate4_invariants.py -v` | G4-01, G4-05 |
| **G4-09** | GitHub Actions CI Pipeline & `Makefile` `test-gate4` Target | Deployer | §12 | `.github/workflows/ci.yml`, `Makefile` | `make test-gate4` | G4-01 through G4-08 |
| **G4-10** | Full Gate 4 Verification & Final Evidence Dossier | Tester / Deployer | §12 | `specs/gates.md`, `specs/TASKS.md` | `make test-gate4` | G4-09 |

---

## 5. Parallelization & Worktree Execution Map

```mermaid
flowchart TD
    subgraph Track_A ["Track A: Revisioning & Audit"]
        G4_01["G4-01: Evidence Invalidation, Override & SIU"] --> G4_02["G4-02: Audit Redaction & Retention"]
    end

    subgraph Track_B ["Track B: Mobile Fault Injection"]
        G4_03["G4-03: Outbox Resilience Upgrades"] --> G4_04["G4-04: 7-Mode Fault Injection Tests"]
    end

    subgraph Track_C ["Track C: Local 16GB Mac AI & Security"]
        G4_05["G4-05: Ollama/LiteLLM Provider & Guardrails"] --> G4_06["G4-06: Security Preflight & GCP Runbook"]
    end

    subgraph Track_D ["Convergence: 100-Claim Evals, CI & Release"]
        G4_02 --> G4_07["G4-07: 100-Claim E2E Eval Suite"]
        G4_05 --> G4_07
        G4_02 --> G4_08["G4-08: Cross-Cutting Invariants Suite"]
        G4_04 --> G4_09["G4-09: GitHub Actions CI & Makefile"]
        G4_06 --> G4_09
        G4_07 --> G4_09
        G4_08 --> G4_09
        G4_09 --> G4_10["G4-10: Gate 4 Final Verification & Dossier"]
    end
```

Tracks A, B, and C touch completely disjoint files and can run concurrently (or sequentially via the Specialist Loop), converging at `G4-07`–`G4-10`.
