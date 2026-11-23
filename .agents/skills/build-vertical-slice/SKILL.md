---
name: build-vertical-slice
description: Use when implementing a feature or phase task from specs/TASKS.md across FastAPI, LangGraph, Expo React Native, MCP, or A2A. Do not use for planning or PR review.
---

# Skill: Build Vertical Slice (Builder Agent)

## Objective
Implement one scoped task from `specs/TASKS.md` cleanly, strictly aligned with v2.2 specs and `.agents/rules/*.md`.

## Steps
1. Read the assigned task in `specs/TASKS.md` and the referenced sections of `specs/master-spec.md`, `specs/mobile.openapi.yaml`, and `specs/mobile-ux.md`.
2. Verify whether the task touches shared capabilities (`services/`) vs. transport adapters (`api/`, `mcp/`, `a2a/`). Keep business logic inside `services/`.
3. Implement the change with:
   - Strict tenant/actor derivation from validated auth context.
   - Pydantic / TypeScript schemas matching `mobile.openapi.yaml`, `mcp-tools.json`, or `a2a-partner-contract.json`.
   - Atomic DB transactions for claim creation, evidence linkage, idempotency completion, and outbox event writes.
   - Fail-safe routing to `PENDING_REVIEW` (`AGENT_ERROR`) on unrecoverable node errors.
4. Write unit and integration tests covering happy path, error/retry path, and cross-tenant denial.
5. Run local linters, type checks, and tests; fix all failures before handing off to the Reviewer Agent.
