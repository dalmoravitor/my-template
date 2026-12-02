# Common tasks. Run `make help` to list them.
.DEFAULT_GOAL := help
BASE_URL ?= http://localhost:8000

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

install: ## Install all dependencies (all extras + dev) with uv
	uv sync --all-extras

run: ## Run the API locally with auto-reload (SQLite unless DATABASE_URL is set)
	uv run alembic upgrade head
	uv run uvicorn app.main:app --reload --host 0.0.0.0 --port $${PORT:-8000}

test: ## Run the test suite
	uv run pytest

lint: ## Lint and check formatting
	uv run ruff check .
	uv run ruff format --check .

fmt: ## Auto-fix lint issues and format
	uv run ruff check --fix .
	uv run ruff format .

migrate: ## Apply migrations (alembic upgrade head)
	uv run alembic upgrade head

migration: ## Create a migration from model changes: make migration m="add orders"
	uv run alembic revision --autogenerate -m "$(m)"

up: ## Start app + Postgres with docker compose
	docker compose up --build

down: ## Stop docker compose services (add -v manually to drop the DB volume)
	docker compose down

smoke: ## Smoke-test a running deployment: make smoke BASE_URL=https://x.up.railway.app API_KEY=...
	API_KEY=$(API_KEY) ./scripts/smoke_test.sh $(BASE_URL)

.PHONY: help install run test lint fmt migrate migration up down smoke
