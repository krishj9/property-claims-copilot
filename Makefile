.PHONY: all validate-contracts test-backend test-mobile test eval-rag eval-fraud test-gate2 dev clean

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

test: validate-contracts test-backend test-mobile

test-gate2: test eval-rag eval-fraud

dev:
	docker compose up -d

clean:
	docker compose down -v
