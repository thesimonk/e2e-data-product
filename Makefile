PYTHON ?= python3
VENV   := .venv
BIN    := $(VENV)/bin

.DEFAULT_GOAL := help
.PHONY: help setup up down logs lint format test test-all test-db test-db-down init-db pipeline profile perf clean

help: ## Show available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-10s %s\n", $$1, $$2}'

$(BIN)/python:
	$(PYTHON) -m venv $(VENV)
	$(BIN)/pip install --upgrade pip

setup: $(BIN)/python ## Create the virtualenv and install the package with dev tools
	$(BIN)/pip install -e ".[dev]"

up: ## Build and start the whole stack (db, load, scheduler, dashboard on :8050)
	docker compose up --build -d
	@echo "Dashboard: http://localhost:8050"

down: ## Stop the stack (data is kept in the pgdata volume)
	docker compose down

logs: ## Follow the logs of the stack
	docker compose logs -f

lint: ## Run ruff lint and format checks
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

format: ## Auto-fix lint issues and format code
	$(BIN)/ruff check --fix .
	$(BIN)/ruff format .

test: ## Run the test suite
	$(BIN)/pytest

test-db: ## Start a throwaway PostgreSQL for integration tests (port 55432); safe to repeat
	@docker inspect funnel-test-db >/dev/null 2>&1 || \
		docker run -d --rm --name funnel-test-db -e POSTGRES_PASSWORD=test -p 55432:5432 postgres:16-alpine
	@until docker exec funnel-test-db pg_isready -U postgres -q; do sleep 1; done

test-all: test-db test ## Start the test database if needed, then run every test

test-db-down: ## Stop the integration-test PostgreSQL
	docker stop funnel-test-db

init-db: ## Create or update warehouse tables (uses .env)
	$(BIN)/funnel-etl init-db

pipeline: ## Run the pipeline once (uses .env)
	$(BIN)/funnel-etl run

profile: ## Profile the raw extracts into docs/data_profile.md
	$(BIN)/python scripts/profile_data.py --data-dir data/raw --out docs/data_profile.md

perf: ## Time every query on the perf database (see docs/performance.md)
	$(BIN)/python scripts/perf.py benchmark

clean: ## Remove the virtualenv and caches
	rm -rf $(VENV) .pytest_cache .ruff_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
