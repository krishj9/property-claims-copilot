---
name: deploy-release
description: Use when building/running the local Docker stack, creating Expo EAS dev builds, configuring CI pipelines, or preparing a portfolio demo release. Do not use for application feature coding.
---

# Skill: Deploy & Release (Deployer Agent)

## Objective
Package, verify, and deploy the backend, local infrastructure, and Expo dev builds safely without bypassing gates.

## Steps
1. Confirm `specs/gates.md` shows the target phase gate is **GREEN** and OpenAPI client generation is clean.
2. **Backend & local infra**: Validate `docker-compose.yml` (FastAPI, Postgres/pgvector, object storage, mock partner/model modes) starts cleanly from scratch and passes `/health` + smoke tests.
3. **Mobile (Expo)**: Run `expo-doctor`, verify pinned SDK/Router compatibility, and trigger an **EAS Dev Build** (never rely on Expo Go for native modules/auth).
4. **CI/CD**: Ensure GitHub Actions (or equivalent) runs OpenAPI validation, unit tests, fast 20-claim eval slice, and `expo-doctor` on every PR.
5. **Release checklist**: Verify no secrets or real PII in repo/env examples, confirm audit-log retention defaults, and update the demo runbook.
