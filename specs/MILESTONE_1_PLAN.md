# Milestone 1 — Detailed Implementation Plan (Vertical Slice with Mock AI)

- **Workflow**: Simplified Sequential Specialist Loop (`Planner → Builder → Reviewer → Tester → Deployer`)
- **Spec Baseline**: `specs/master-spec.md` (v2.2), `specs/mobile-ux.md` (v2.2), `specs/mobile.openapi.yaml` (v2.2)
- **Goal**: Ship a complete, runnable end-to-end vertical slice using **mock AI** and **authored synthetic two-carrier fixtures (`D11`)** — proving auth, tenant isolation, session-scoped evidence, whole-file retries, atomic idempotent claim submission, and mandatory human approval before introducing LLMs or external datasets.

---

## 1. Exact Repository & Folder Structure

```text
claims-copilot/
├─ AGENTS.md
├─ .agents/                         # Rules & skills (from Antigravity bundle)
├─ specs/                           # v2.2 spec bundle + gates.md + MILESTONE_1_PLAN.md
├─ docker-compose.yml               # Postgres 16 (pgvector), MinIO, FastAPI
├─ Makefile                         # Single-command dev, lint, codegen, and test targets
├─ fixtures/
│  └─ carriers/
│     ├─ carrier_a.json             # Disjoint seeded users, HO-3 policies, thresholds
│     └─ carrier_b.json             # Second carrier for tenant-isolation tests
├─ backend/
│  ├─ pyproject.toml                # UV-managed Python 3.12+ (FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, pytest)
│  ├─ alembic/                      # DB migrations
│  └─ app/
│     ├─ main.py                    # FastAPI app, RFC-7807 Problem exception handler, /health
│     ├─ config.py                  # Settings (DB, MinIO, mock-OIDC toggle, retention)
│     ├─ auth.py                    # OIDC JWT validation -> TenantContext(tenant_id, actor_id, role)
│     ├─ db/
│     │  ├─ session.py              # Async SQLAlchemy engine/session
│     │  └─ models.py               # All Milestone 1 tables (Section 2)
│     ├─ services/                  # Reusable capability layer (shared by REST, future MCP/A2A)
│     │  ├─ policy_service.py       # Tenant-scoped policy lookup
│     │  ├─ session_service.py      # Intake state, durable envelopes, mock Intake Agent
│     │  ├─ evidence_service.py     # Quarantine -> validate (MIME/size/SHA-256) -> accept/reject
│     │  ├─ claim_service.py        # Atomic submit transaction + idempotency + outbox event
│     │  └─ review_service.py       # Human approval/override tied to exact claim revision
│     ├─ api/v1/
│     │  ├─ policies.py             # GET /policies
│     │  ├─ sessions.py             # POST/GET /sessions, POST /messages, GET /stream (SSE)
│     │  ├─ evidence.py             # POST/GET /sessions/{id}/evidence, /claims/{id}/evidence
│     │  ├─ claims.py               # POST/GET /claims, GET /claims/{id}, GET /outcome
│     │  └─ adjuster.py             # Internal MVP endpoint: POST /adjuster/claims/{id}/approve
│     └─ tests/
│        ├─ conftest.py             # Test DB, MinIO mock, carrier_a & carrier_b JWT fixtures
│        ├─ test_vertical_slice.py  # Session -> evidence -> attest -> submit -> human approve -> outcome
│        ├─ test_idempotency.py     # Replay (200), conflict (409), in-progress (409), concurrent submit
│        └─ test_tenant_isolation.py# Cross-carrier denial across policies, sessions, evidence, claims
└─ mobile/
   ├─ package.json                  # Expo + React Native + Expo Router + TanStack Query + expo-sqlite
   ├─ app.json                      # EAS dev build config, scheme, permissions
   └─ src/
      ├─ api/
      │  ├─ generated/              # Generated from specs/mobile.openapi.yaml
      │  └─ client.ts               # Auth header injection + RFC-7807 error parser
      ├─ outbox/
      │  ├─ db.ts                   # SQLite outbox + id_map tables (account-scoped)
      │  └─ dispatcher.ts           # Single-flight FIFO worker: evidence -> wait accepted -> submit
      └─ app/
         ├─ _layout.tsx             # Auth gate (Stack.Protected)
         ├─ (auth)/sign-in.tsx      # Mock OIDC / dev login for carrier_a / carrier_b
         └─ (app)/
            ├─ (tabs)/index.tsx     # Dashboard (home.report, active claims, local outbox queue)
            └─ claims/
               ├─ new.tsx           # Pre-Intake Gate (select policy, peril, date, emergency)
               ├─ [id]/chat.tsx     # Envelope renderer (7 discriminated kinds) + summary/attest
               ├─ [id]/evidence.tsx # Camera/picker + whole-file upload + status
               ├─ [id]/index.tsx    # Claim detail timeline (user-safe statuses only)
               └─ [id]/outcome.tsx  # Human-approved resolution screen
```

---

## 2. Database Schema (PostgreSQL — Alembic Migration `0001_milestone1`)

Every table enforces `tenant_id` scoping.

| Table | Key Columns | Constraints / Notes |
|---|---|---|
| `policies` | `id`, `tenant_id`, `policy_id`, `version`, `effective_from`, `effective_to`, `document_ids` (JSONB) | `UNIQUE(tenant_id, policy_id, version)`; seeded from `fixtures/carriers/*.json` |
| `intake_sessions` | `session_id`, `tenant_id`, `actor_id`, `policy_id`, `revision` (INT), `state` (`intake\|ready\|submitted\|expired`), `slots` (JSONB), `created_at` | `PRIMARY KEY(session_id)`; tenant checked on every query |
| `session_messages` | `id` (BIGSERIAL cursor), `session_id`, `tenant_id`, `message_id`, `client_turn_id`, `kind`, `payload` (JSONB), `created_at` | `UNIQUE(session_id, client_turn_id)` for user turn dedup; `id` is SSE `Last-Event-ID` |
| `evidence_items` | `evidence_id`, `tenant_id`, `session_id`, `claim_id` (NULL until submit), `slot_id`, `status` (`received\|scanning\|accepted\|rejected`), `sha256`, `media_type`, `file_name`, `object_key`, `rejection_reason` | Belongs to `session_id` first; linked to `claim_id` atomically on submit |
| `claims` | `claim_id`, `tenant_id`, `actor_id`, `session_id`, `claim_reference`, `status` (`processing\|adjuster_review\|needs_info\|resolved`), `version` (INT), `attested_revision`, `snapshot` (JSONB), `created_at` | `UNIQUE(tenant_id, session_id)` prevents duplicate claims permanently |
| `idempotency_keys` | `tenant_id`, `actor_id`, `key`, `request_sha256`, `status` (`in_progress\|completed`), `response_status`, `response_body` (JSONB), `created_at` | `PRIMARY KEY(tenant_id, actor_id, key)`; 30-day retention in demo |
| `outbox_events` | `event_id`, `tenant_id`, `aggregate_id`, `event_type`, `payload` (JSONB), `published_at` | Written in the **same DB transaction** as `claims` insert |
| `audit_logs` | `audit_id`, `tenant_id`, `actor_id`, `actor_type`, `claim_id`, `run_id`, `event_type`, `versions` (JSONB), `decision`, `override_reason`, `created_at` | Append-only; records every submit and human approval |

---

## 3. Backend FastAPI Endpoints (Milestone 1 Scope)

All endpoints validate the Bearer JWT and derive `TenantContext(tenant_id, actor_id, role)` server-side. All errors return RFC-7807 `application/problem+json`.

| Method & Path | Service Call | Key Rules |
|---|---|---|
| `GET /v1/policies` | `policy_service.list_policies` | Returns only authenticated tenant's policies |
| `POST /v1/sessions` | `session_service.create_session` | Requires `Idempotency-Key`; binds policy; emits initial mock `Envelope` |
| `GET /v1/sessions/{sessionId}` | `session_service.get_session` | Returns full durable message history + `lastEventId` for kill/reopen recovery |
| `POST /v1/sessions/{sessionId}/messages` | `session_service.post_message` | Requires `Idempotency-Key`; dedups by `clientTurnId`; mock agent advances slots until `summary_card` |
| `GET /v1/sessions/{sessionId}/stream` | `session_service.stream_events` | SSE `event: message.created`; supports `Last-Event-ID` cursor replay |
| `POST /v1/sessions/{sessionId}/evidence` | `evidence_service.upload_session_evidence` | Multipart (`file` + JSON `metadata`); validates JPEG/PNG/PDF, ≤10 MiB, ≤10 files, SHA-256; whole-file retry only |
| `GET /v1/sessions/{sessionId}/evidence/{evidenceId}` | `evidence_service.get_evidence` | Returns `received\|scanning\|accepted\|rejected` |
| `POST /v1/claims` | `claim_service.submit_claim` | **Single DB transaction**: verify `attested=True` + `confirmedRevision` + required evidence `accepted` → insert `claims` → link `evidence_items.claim_id` → mark `idempotency_keys` completed → insert `outbox_events` (`claim.submitted`) → write `audit_logs`. Returns `201` first time, `200` on replay, `409 IDEMPOTENCY_CONFLICT` on mismatched hash, `409 SUBMISSION_IN_PROGRESS` on concurrent lock. |
| `GET /v1/claims` | `claim_service.list_claims` | Paginated (`cursor`, `limit`) + optional `sessionId` filter for outbox orphan reconciliation |
| `GET /v1/claims/{claimId}` | `claim_service.get_claim` | User-safe status + timeline + evidence list (never exposes internal fraud/error fields) |
| `GET /v1/claims/{claimId}/outcome` | `review_service.get_outcome` | Returns `409 CLAIM_NOT_RESOLVED` until human-approved; returns `Resolution` once approved |
| `POST /v1/adjuster/claims/{claimId}/approve` | `review_service.approve_claim` | Requires `role=adjuster`; binds approval to exact `claim.version`; transitions claim to `resolved` + writes `audit_logs` |

---

## 4. Expo Mobile App Scope (Milestone 1)

1. **Codegen first**: Generate TypeScript client + TanStack Query hooks from `specs/mobile.openapi.yaml` into `mobile/src/api/generated/`.
2. **Auth (`sign-in.tsx`)**: Dev login switcher for `carrier_a` / `carrier_b` seeded users (mints local OIDC dev JWTs stored in `expo-secure-store`).
3. **Dashboard (`(tabs)/index.tsx`)**: Lists `GET /v1/claims` + separate "Queued Locally" section from SQLite outbox; `testID="home.report"` button.
4. **Pre-Intake (`claims/new.tsx`)**: Policy picker (`GET /v1/policies`), peril chips, loss date, emergency toggle → `POST /v1/sessions`.
5. **Intake Chat (`claims/[id]/chat.tsx`)**: Renders all 7 `Envelope` kinds (`text`, `option_select`, `date_input`, `amount_input`, `evidence_request`, `summary_card`, `handoff_notice`); `summary_card` shows revision + attestation checkbox (`testID="review.attest"`).
6. **Evidence Capture (`claims/[id]/evidence.tsx`)**: `expo-image-picker` / `expo-document-picker`, computes SHA-256, queues whole-file upload to `POST /v1/sessions/{id}/evidence`, displays `accepted` / `rejected` status.
7. **Offline Outbox (`src/outbox/dispatcher.ts`)**: Single-flight FIFO worker scoped to `(tenant_id, actor_id)`:
   - Uploads queued required evidence first.
   - Polls until required evidence is `accepted` (blocks submit with repair UX if `rejected`).
   - Submits frozen attested payload to `POST /v1/claims` using the `Idempotency-Key` minted once at enqueue.
   - Commits `status=done` + `serverClaimId` atomically in SQLite.
   - Stops immediately on sign-out/account switch.
8. **Claim Detail & Outcome (`claims/[id]/index.tsx`, `outcome.tsx`)**: Shows user-safe timeline and human-approved `Resolution` once adjuster approves.

---

## 5. Sequential Specialist Handoff & Verification Commands

Run these steps in order in Antigravity **Local Mode**:

1. **Builder Agent (`build-vertical-slice` + `sync-openapi-client`)**:
   - Build `docker-compose.yml`, `fixtures/carriers/`, `backend/`, and `mobile/` per Sections 1–4.
   - Run locally:
     ```bash
     make validate-contracts
     cd backend && uv run pytest -v
     cd mobile && npx tsc --noEmit
     ```
2. **Reviewer Agent (`review-pr`)**:
   - Audit against `.agents/rules/01`–`05`: verify atomic `submit_claim` transaction, zero cross-tenant leaks, no `uploadOffset`, and no customer-facing resolution without `review_service.approve_claim`.
3. **Tester Agent (`run-eval-gate`)**:
   - Execute full Milestone 1 verification and record exact outputs in `specs/gates.md`:
     ```bash
     docker compose up -d
     curl -sf http://localhost:8080/health
     cd backend && uv run pytest tests/test_vertical_slice.py tests/test_idempotency.py tests/test_tenant_isolation.py -v
     cd mobile && npx expo-doctor && npx tsc --noEmit
     ```
   - Verify **0** duplicate claims on replay/concurrency, **0** cross-tenant reads, and **0** unapproved customer outcomes.
4. **Deployer Agent (`deploy-release`)**:
   - Verify clean `docker compose down -v && docker compose up -d` boot from scratch and tag `milestone-1-green` before starting Milestone 2 (Coverage RAG & Intake AI).
