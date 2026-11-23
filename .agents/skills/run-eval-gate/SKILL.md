---
name: run-eval-gate
description: Use when validating a phase exit gate (Gate 0–4), running the 100-claim eval suite, running Maestro mobile e2e tests, or testing fault injection. Do not use for writing application features.
---

# Skill: Run Eval & Phase Gate (Tester / Eval Agent)

## Objective
Execute automated verification and record honest, reproducible gate results in `specs/gates.md`.

## Steps
1. Identify the target gate in `specs/master-spec.md` §12 (Gate 0–4) or PR fast slice.
2. Run the required test suites:
   - Backend unit + integration + cross-tenant isolation tests.
   - Offline outbox fault-injection tests (lost ACK, duplicate submit, rejected required file, account switch).
   - RAG retrieval (`Recall@10 ≥ 0.90`) and faithfulness (`≥ 0.95`) evals.
   - Fraud ML baseline evaluation (PR-AUC, precision/recall at capacity, calibration/Brier).
   - 100-claim end-to-end suite (incl. 10 prompt-injection/exfiltration cases and 10 tenant/partner auth cases).
   - Maestro mobile e2e suite using `specs/mobile-ux.md` `testID`s.
3. Verify hard safety invariants: **0** unauthorized customer outcomes, **0** cross-tenant reads, **0** duplicate claims/events.
4. Record exact commands run, timestamps, pass/fail counts, latency p95, and measured model cost in `specs/gates.md`.
5. Mark the gate `GREEN` only if every required check executed and passed; otherwise mark `RED` with failure diagnostics.
