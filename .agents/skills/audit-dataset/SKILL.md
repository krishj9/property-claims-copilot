---
name: audit-dataset
description: Use during Gate 0 or before ingesting any new public insurance dataset (D1–D10) to verify license, schema, provenance, and leakage risks. Do not use for model training.
---

# Skill: Audit Dataset (Planner / Data Agent)

## Objective
Enforce `specs/master-spec.md` §13: no public dataset enters the pipeline until its rights, schema, and leakage risks are verified.

## Steps
1. Inspect the candidate dataset source URL and pin an exact revision, commit hash, or download checksum.
2. Record the exact license text and confirm whether redistribution or derivative synthetic generation is permitted.
3. Inspect the schema, row count, line of business, and target label definition.
4. Run a leakage audit: flag any post-decision fields (e.g., final settlement amount, adjuster close code) that must be excluded from Tier-1 fraud features.
5. Write an audit entry to `specs/dataset-audit.md` with a clear `APPROVE | RESTRICT | REJECT` decision. If rejected, fall back to authored synthetic fixtures (`D11`).
