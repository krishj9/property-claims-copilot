# Claims Copilot — Deployment & Security Runbook

## 1. Recommended Local Demo Setup (16GB Mac — Zero Cloud Risk, $0 Cost)

1. **Pull right-sized local models in Ollama**:
   ```bash
   ollama pull gemma4
   ollama pull qllama/bge-small-en-v1.5
   ```
2. **Start Core Stack + LiteLLM Gateway**:
   ```bash
   docker compose -f docker-compose.yml -f docker-compose.local-ai.yml up -d --build
   docker compose exec backend alembic upgrade head
   curl -sf http://localhost:8080/health
   ```
3. **Run Local LLM Smoke Test**:
   ```bash
   cd backend
   LLM_PROVIDER=ollama LLM_MODEL=gemma4 uv run python scripts/smoke_test_local_llm.py
   ```
4. **Run Expo Mobile Dev Build** (never rely on Expo Go for native SQLite/SecureStore):
   ```bash
   cd mobile && npx expo-doctor && npx expo run:ios
   ```

---

## 2. Optional Locked-Down GCP Cloud Run Deployment

> **Security Warning**: Never deploy a public unauthenticated demo with `MOCK_OIDC=true`. Bots continuously scan public repositories for dev endpoints (`/dev/token`) and default secrets.

### Mandatory Hardening Checklist Before Deploying to GCP
1. **Isolated GCP Project**: Use a dedicated sandbox GCP project with **zero** personal or production workloads.
2. **Disable Dev Auth**:
   - Set `ENVIRONMENT=production` and `MOCK_OIDC=false`.
   - Store a random 256-bit `JWT_SECRET` (or real OIDC JWKS issuer via Firebase Auth / Auth0 / GCP IAP) in **GCP Secret Manager**.
   - Run `ENVIRONMENT=production MOCK_OIDC=false JWT_SECRET=<secret> python3 scripts/security_preflight.py`.
3. **Ingress & Identity Protection**:
   - Deploy Cloud Run with `--no-allow-unauthenticated` behind **Identity-Aware Proxy (IAP)** or an invite-only auth proxy.
4. **Prevent Denial-of-Wallet (Bill Shock)**:
   - Set a **\$5–\$10 monthly budget alert** + hard **Vertex AI requests-per-minute quota**.
   - Enable **GCP Model Armor** on Vertex AI endpoints alongside `GuardrailService`.
5. **Least-Privilege Service Account**:
   - Grant the Cloud Run service account ONLY: `roles/storage.objectAdmin` on its single private evidence bucket, `roles/secretmanager.secretAccessor` on its app secrets, and `roles/aiplatform.user` (never `Editor` or `Owner`).
6. **Retention Defaults (Demo Settings)**:
   - Unsubmitted session evidence: 7 days (`EvidenceService.purge_expired_evidence`).
   - Idempotency keys: 30 days (`IdempotencyService.purge_expired_keys`); permanent `UNIQUE(tenant_id, session_id)` on `claims` remains active.
