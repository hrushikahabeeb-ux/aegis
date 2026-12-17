# AegisCI: one-command workflows (macOS / Linux).
PY ?= python3
VENV_PY := backend/.venv/bin/python

.PHONY: help setup dev backend frontend test test-backend test-frontend e2e test-all live-check reset clean

help:
	@echo "make setup        install backend (venv) and frontend (npm), create .env files"
	@echo "make dev          run backend :8000 and dashboard :5173 together"
	@echo "make test         backend pytest + frontend unit tests, type-check, build, lint"
	@echo "make e2e          browser tests: real dashboard against the real backend"
	@echo "make test-all     everything above"
	@echo "make live-check   verify your GitHub token, Gemini key and webhook (ARGS='--repo you/demo --webhook-url ...')"
	@echo "make reset        delete all runs from the running backend"

setup:
	@$(PY) -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Python 3.11+ is required (found $$($(PY) --version)). On macOS: brew install python@3.12, then: make setup PY=python3.12"; exit 1; }
	@node -e 'const [a,b]=process.versions.node.split(".").map(Number); process.exit(a>22||(a===22&&b>=12)||(a===20&&b>=19)?0:1)' || { echo "Node.js 20.19+ or 22.12+ is required (found $$(node -v)). On macOS: brew install node"; exit 1; }
	cd backend && $(PY) -m venv .venv && .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q -r requirements.txt
	@test -f backend/.env || cp backend/.env.example backend/.env
	cd frontend && npm install --no-audit --no-fund
	@test -f frontend/.env.local || echo "VITE_AEGIS_API_URL=http://localhost:8000" > frontend/.env.local
	@echo "Setup complete. Run: make dev"

dev:
	./scripts/dev.sh

backend:
	cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && npm run dev

test: test-backend test-frontend

test-backend:
	cd backend && .venv/bin/python -m pytest -q

test-frontend:
	cd frontend && npm test && npm run build && npm run lint

e2e:
	$(VENV_PY) -m pip install -q -r e2e/requirements.txt
	@if [ -z "$$AEGIS_E2E_CHROME" ]; then $(VENV_PY) -m playwright install chromium; fi
	cd e2e && ../$(VENV_PY) -m pytest -q

test-all: test e2e

live-check:
	cd backend && .venv/bin/python scripts/live_check.py $(ARGS)

reset:
	@curl -s -X DELETE http://localhost:8000/api/runs && echo

clean:
	rm -rf backend/data backend/.pytest_cache frontend/dist e2e/screenshots e2e/.pytest_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
