.PHONY: all validate-contracts test-backend test-mobile test eval-rag eval-fraud test-gate2 test-mcp test-a2a test-gate3 eval-100 security-preflight test-gate4 dev dev-local-ai dev-docker-ai index-corpus clean

PYTHON ?= ./backend/.venv/bin/python

all: validate-contracts test-backend test-mobile

validate-contracts:
	$(PYTHON) scripts/validate_and_sync.py

test-backend:
	cd backend && uv run pytest -v

test-mobile:
	cd mobile && npx tsc --noEmit && npm test

eval-rag:
	cd backend && uv run python scripts/run_rag_evals.py

eval-fraud:
	cd backend && uv run python scripts/run_fraud_evals.py

test-mcp:
	cd backend && uv run pytest tests/mcp/ -v

test-a2a:
	cd backend && uv run pytest tests/a2a/ -v

eval-100:
	cd backend && uv run python scripts/run_100_claim_evals.py

security-preflight:
	$(PYTHON) scripts/security_preflight.py

test: validate-contracts test-backend test-mobile

test-gate2: test eval-rag eval-fraud

test-gate3: test-gate2 test-mcp test-a2a

test-gate4: test-gate3 eval-100 security-preflight

dev:
	docker compose up -d

index-corpus:
	cd backend && uv run alembic upgrade head && LLM_PROVIDER=ollama LLM_BASE_URL=http://localhost:11434 EMBEDDING_MODEL=qllama/bge-small-en-v1.5 uv run python scripts/index_policy_corpus.py

dev-local-ai:
	cd backend && uv run alembic upgrade head && LLM_PROVIDER=ollama LLM_BASE_URL=http://localhost:11434 LLM_MODEL=gemma4 EMBEDDING_MODEL=qllama/bge-small-en-v1.5 LLM_TIMEOUT_SECONDS=90 uv run uvicorn app.main:app --reload --port 8080

dev-docker-ai:
	docker compose -f docker-compose.yml -f docker-compose.local-ai.yml up -d --build

clean:
	docker compose down -v
