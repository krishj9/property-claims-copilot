---
name: sync-openapi-client
description: Use whenever specs/mobile.openapi.yaml changes to validate the OpenAPI 3.1 contract and regenerate the typed TypeScript client for the Expo mobile app. Do not use for unrelated UI edits.
---

# Skill: Sync OpenAPI Client (Builder Agent)

## Objective
Maintain `specs/mobile.openapi.yaml` as the single source of truth between FastAPI and Expo.

## Steps
1. Validate `specs/mobile.openapi.yaml` with the project's OpenAPI 3.1 validator (check all `$ref`s, `oneOf` discriminators on `Envelope`, `Idempotency-Key` headers, and RFC-7807 `Problem` responses).
2. Regenerate the TypeScript client and TanStack Query hooks into `mobile/src/api/generated/`.
3. Run `tsc --noEmit` in `mobile/` to catch any breaking contract changes across screens (`S1`–`S14`) and the offline outbox.
4. Confirm backend FastAPI routes match the OpenAPI spec (schema diff test).
5. Commit spec + generated client + any required screen updates in the same PR.
