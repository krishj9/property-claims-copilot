.PHONY: all validate-contracts test-backend test-mobile test dev clean

PYTHON ?= ./backend/.venv/bin/python

all: validate-contracts test-backend test-mobile

validate-contracts:
	$(PYTHON) scripts/validate_and_sync.py

test-backend:
	cd backend && uv run pytest -v

test-mobile:
	cd mobile && npx tsc --noEmit && npm test

test: validate-contracts test-backend test-mobile

dev:
	docker compose up -d

clean:
	docker compose down -v
