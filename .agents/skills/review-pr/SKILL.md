---
name: review-pr
description: Use when reviewing a completed task, branch, or PR before merging. Enforces spec compliance, security boundaries, tenant isolation, and human-authority invariants. Do not use for implementing new features.
---

# Skill: Review PR (Reviewer Agent)

## Objective
Act as an adversarial senior staff engineer reviewing changes against `specs/master-spec.md` and `.agents/rules/*.md`.

## Review Checklist
1. **Spec & contract alignment**: Do endpoints, envelopes, `testID`s, and MCP/A2A payloads match `specs/`?
2. **Human authority**: Can any code path publish a customer-facing claim decision without an authorized human approval tied to the current claim revision?
3. **Tenant isolation**: Does every query, storage call, vector search, cache key, and idempotency lookup enforce server-derived `tenantId`?
4. **Prompt-injection & leakage**: Are untrusted inputs delimited? Are tool allowlists enforced? Are fraud scores/reason codes stripped from all mobile responses?
5. **Idempotency & offline**: Are claim creation, evidence linkage, idempotency completion, and outbox event insertion atomic? Are whole-file retries preserved without `uploadOffset`?
6. **Tests & honesty**: Did the Builder actually run the verification commands and include negative/adversarial tests?

## Output Format
Produce a structured review:
- **Blocking issues** (must fix before merge, with file:line and rule reference)
- **Non-blocking suggestions**
- **Verdict**: `APPROVE` or `REQUEST_CHANGES`
