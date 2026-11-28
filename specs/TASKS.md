# Claims Copilot — Delivery Tasks: Gate 4 (Fault Injection, Revisioning, 100-Claim Evals & Release Hardening)

**Status:** Complete  
**Gate 4 Status:** **GREEN (APPROVED)**  
**Detailed Plan:** [`specs/GATE_4_PLAN.md`](GATE_4_PLAN.md)  
**Target Delivery Gate:** Gate 4 per `specs/master-spec.md` §12

---

## Gate 4 Atomic Task Breakdown

| Task ID | Task Name | Owner Role | Spec Section | Target Files | Verification Command | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **G4-01** | Material Evidence Approval Invalidation, Override & SIU Action | Builder (Backend) | §4, §6, §11 | `backend/app/services/evidence_service.py`, `backend/app/services/review_service.py`, `backend/app/api/v1/adjuster.py`, `backend/tests/test_approval_revisioning.py` | `cd backend && uv run pytest tests/test_approval_revisioning.py -v` | **DONE** |
| **G4-02** | Audit Tamper/Redaction Verification & Idempotency Retention Guard | Builder (Backend) | §5, §11 | `backend/app/services/idempotency_service.py`, `backend/tests/test_approval_revisioning.py` | `cd backend && uv run pytest tests/test_approval_revisioning.py -v` | **DONE** |
| **G4-03** | Mobile Outbox Hardening (401 Pause, 409 Split, Backoff, Reconciliation) | Builder (Mobile) | §5 | `mobile/src/outbox/db.ts`, `mobile/src/outbox/dispatcher.ts` | `make test-mobile` | **DONE** |
| **G4-04** | Mobile Offline Fault-Injection Test Suite (7 Fault Modes) | Tester (Mobile) | §5, §12 | `mobile/__tests__/outbox_fault_injection.test.mjs` | `make test-mobile` | **DONE** |
| **G4-05** | Pluggable `ModelProvider` (Ollama/LiteLLM/Vertex) & Guardrail Service | Builder (Backend) | §2, §11, §12 | `backend/app/config.py`, `backend/app/services/model_provider.py`, `backend/app/services/guardrail_service.py`, `docker-compose.local-ai.yml`, `backend/tests/test_model_provider_and_guardrails.py` | `cd backend && uv run pytest tests/test_model_provider_and_guardrails.py -v` | **DONE** |
| **G4-06** | Security Preflight Script & Local 16GB Mac / Locked-Down GCP Runbook | Deployer | §11, §12 | `scripts/security_preflight.py`, `docs/DEPLOYMENT_RUNBOOK.md` | `python3 scripts/security_preflight.py` | **DONE** |
| **G4-07** | 100-Claim End-to-End Evaluation Suite (50/10/10/10/10/10) | Tester | §12 | `backend/scripts/run_100_claim_evals.py` | `cd backend && uv run python scripts/run_100_claim_evals.py` | **DONE** |
| **G4-08** | Cross-Cutting Tenant Isolation & Concurrency Invariants Suite | Tester | §3, §5, §12 | `backend/tests/test_gate4_invariants.py` | `cd backend && uv run pytest tests/test_gate4_invariants.py -v` | **DONE** |
| **G4-09** | GitHub Actions CI Pipeline & `Makefile` `test-gate4` Target | Deployer | §12 | `.github/workflows/ci.yml`, `Makefile` | `make test-gate4` | **DONE** |
| **G4-10** | Full Gate 4 Verification & Final Evidence Dossier | Tester / Deployer | §12 | `specs/gates.md`, `specs/TASKS.md` | `make test-gate4` | **DONE** |
