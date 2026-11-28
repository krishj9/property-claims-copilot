# Claims Copilot (Gates 1–4: GREEN)

Claims Copilot is a multi-tenant, agentic property insurance claims processing platform combining **Policy-Grounded Hybrid RAG**, **3-Tier Predictive Fraud Screening**, **LangGraph Orchestration**, **MCP Tools & Simulated A2A Inspection Partner**, **Offline-First Mobile App**, and **Mandatory Human Adjuster Approval**.

## Interactive Architecture & Design Presentation

Explore the beginner-friendly visual slide deck explaining the system architecture, RAG, fraud ML, MCP/A2A, offline resilience, and local 16GB Mac setup:

- **GitHub Pages (Live Presentation)**: [https://krishj9.github.io/property-claims-copilot/](https://krishj9.github.io/property-claims-copilot/) *(enable once in GitHub Repo Settings → Pages → Deploy from `main` branch `/docs` folder)*
- **Instant GitHub HTML Preview**: [View Live Slide Deck via HTMLPreview](https://htmlpreview.github.io/?https://github.com/krishj9/property-claims-copilot/blob/main/docs/index.html)
- **Local / Source File**: [docs/index.html](docs/index.html) *(100% self-contained — double-click to open in any browser)*

> [!NOTE]
> **Deployment with `deploy-release` skill**:
> If you are working with an Antigravity agent or using the agent CLI, you can deploy and run the local release stack directly using the `deploy-release` skill (`.agents/skills/deploy-release/SKILL.md`). It automates Gate verification (`specs/gates.md`), Docker stack orchestration, and health verification.

---

## Architecture Overview

- **Backend API**: Python 3.12+ / FastAPI / SQLAlchemy 2 (asyncio) / Alembic / asyncpg & aiosqlite.
- **Database & Storage**: PostgreSQL 16 (`pgvector/pgvector:pg16`), LocalStack S3 for object storage.
- **Mobile Client**: Expo (React Native) / TypeScript / TanStack Query / SQLite offline outbox.
- **Security & Multi-Tenancy**: OIDC JWT tenant & actor derivation on every endpoint, CAS versioning for adjuster authority, and RFC-7807 problem json errors.

---

## Quick Start: Deploy & Run Locally

### 1. Prerequisites
- [Docker](https://www.docker.com/) & Docker Compose
- [Node.js](https://nodejs.org/) (v20+ recommended)
- [uv](https://docs.astral.sh/uv/) (Python package manager)

---

### 2. Running the Backend & Infrastructure Stack

You can launch the complete containerized stack using Docker Compose:

```bash
# Start PostgreSQL, LocalStack S3, and the FastAPI backend
make dev
# or: docker compose up -d
```

Check backend health:
```bash
curl -i http://localhost:8080/health
# Expected: HTTP/1.1 200 OK {"status":"ok"}
```

To view container logs or teardown:
```bash
# View backend logs
docker compose logs -f backend

# Stop and remove containers and volumes
make clean
# or: docker compose down -v
```

---

### 3. Running the Backend in Local Development (without Docker)

By default, the application runs on **zero-install file-backed SQLite** (`./claims_copilot.db`), meaning **you do not need PostgreSQL installed** to run locally.

If you wish to use PostgreSQL instead of SQLite, set `DATABASE_URL` in your environment or in `backend/.env`.

#### Option A: Zero-Install SQLite (Default)
No external database services or installations required:

```bash
cd backend

# Install dependencies and sync environment
uv sync --all-extras

# Run Alembic migrations against local SQLite (claims_copilot.db)
uv run alembic upgrade head


# Start local dev server
uv run uvicorn app.main:app --reload --port 8080
```

#### Option B: Local PostgreSQL (Optional)
If you want to run the Python backend locally on your host machine while using PostgreSQL, you can run **just the PostgreSQL container** from the Docker stack (no need to install Postgres on macOS):

```bash
# 1. Start only the PostgreSQL container from the project root
docker compose up -d postgres

# 2. Navigate to backend and point DATABASE_URL to the container (mapped to localhost:5432)
cd backend
export DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5432/claims_copilot"

# 3. Run Alembic migrations against the container database
uv run alembic upgrade head

# 4. Start local dev server
uv run uvicorn app.main:app --reload --port 8080
```

*(Note: If you already have your own standalone PostgreSQL server installed on macOS, substitute your own connection credentials in `DATABASE_URL` above).*

---

### 4. Interactive Testing via Swagger UI / OpenAPI

Once the backend is running (via Docker or local Uvicorn on port `8080`), you can test the entire API interactively in your browser:

- **Swagger UI**: [http://localhost:8080/docs](http://localhost:8080/docs)
- **ReDoc**: [http://localhost:8080/redoc](http://localhost:8080/redoc)
- **OpenAPI JSON**: [http://localhost:8080/openapi.json](http://localhost:8080/openapi.json)

#### Step-by-Step Walkthrough in Swagger UI

1. **Mint a Valid JWT Token (Mock OIDC)**:
   - Expand `POST /dev/token`.
   - Click **Try it out** and submit the body:
     ```json
     {
       "tenantId": "carrier_a",
       "actorId": "usr_a1_claimant"
     }
     ```
   - Copy the returned `accessToken` string.

2. **Authenticate Requests**:
   - Scroll to the top of Swagger UI and click the **Authorize** (lock) button.
   - Enter `Bearer <your_copied_token>` (or just the token if prompted for Bearer).

3. **Explore Carrier Policies**:
   - Expand `GET /v1/policies` and click **Execute**.
   - Confirms tenant isolation: returns only `carrier_a` policies (`POL-A-HO3-001`).

4. **Start an Intake Session**:
   - Expand `POST /v1/sessions` and click **Try it out**.
   - Provide an `Idempotency-Key` header (e.g. `idem_sess_001`).
   - Request body:
     ```json
     {
       "policyId": "POL-A-HO3-001",
       "peril": "water_non_weather",
       "lossDate": "2024-06-01T12:00:00Z"
     }
     ```
   - Copy the returned `sessionId`.

5. **Upload Evidence & Submit Claim**:
   - `POST /v1/sessions/{sessionId}/evidence`: Upload a `.jpg` or `.png` or `.pdf` file with metadata.
   - `POST /v1/claims`: Submit the finalized claim with `Idempotency-Key`, `confirmedRevision`, `attested: true`, and the `evidenceIds`.

6. **Adjuster Review & Customer Outcome**:
   - Mint an adjuster token using `POST /dev/token` with `actorId: "adj_a_staff"`.
   - Authorize with the adjuster token.
   - `POST /v1/adjuster/claims/{id}/approve`: Approve the claim version.
   - `GET /v1/claims/{id}/outcome`: Fetch the human-approved outcome and cited policy clauses.

---

### 5. Running the Mobile App (Expo)

The mobile application connects to the local backend at `http://localhost:8080/v1`:

```bash
cd mobile

# Install dependencies (if not already installed)
npm install

# Start the Expo development server
npm run start
```

Press:
- `w` to open in a web browser.
- `i` to open in the iOS simulator.
- `a` to open in the Android emulator.

#### Pre-Configured Test Users (Mock OIDC)
On the mobile Sign-In screen, you can sign in directly using the seeded carrier fixtures:

- **Carrier A (`carrier_a` - Apex Mutual)**:
  - Claimant: `usr_a1_claimant` (Alice Adams)
  - Policy: `POL-A-HO3-001`
  - Adjuster: `adj_a_staff` (Aaron Adjuster)
- **Carrier B (`carrier_b` - Beacon State)**:
  - Claimant: `usr_b1_claimant` (Bob Brown)
  - Policy: `POL-B-HO3-002`
  - Adjuster: `adj_b_staff` (Betty Adjuster)

---

### 6. Running the Full Verification & Test Suite

Verify all OpenAPI 3.1 contracts, backend unit/isolation tests, and mobile TypeScript/outbox tests:

```bash
# Run all verifications in one command
make test
```

Individual test targets:
```bash
# Validate OpenAPI 3.1 contract and sync typed client + TanStack hooks
make validate-contracts

# Run backend test suite (23 tests: auth, tenant isolation, human gate, idempotency)
make test-backend

# Run mobile type-check and outbox unit tests
make test-mobile
```

To run backend concurrency stress tests against real PostgreSQL:
```bash
TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/claims_copilot uv run --project backend pytest backend/tests/test_idempotency.py -k concurrent
```

---

### 7. Phase Gates Status

For full verification records, test metrics, and safety invariant audits, refer to:
- [specs/gates.md](specs/gates.md) — **Gates 1, 2, 3 & 4 Exit Audits: ALL GREEN** (`make test-gate4`)
- [specs/master-spec.md](specs/master-spec.md) — System Architecture & Delivery Gates
- [docs/DEPLOYMENT_RUNBOOK.md](docs/DEPLOYMENT_RUNBOOK.md) — Local 16GB Mac (Ollama/LiteLLM) & Locked-Down GCP Deployment Guide
