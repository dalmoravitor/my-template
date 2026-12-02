# Tarefas comuns. `make help` lista todas.
.DEFAULT_GOAL := help
BASE_URL ?= http://localhost:8000

help: ## Mostra esta ajuda
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

install: ## Instala todas as dependências (todos os extras + dev) com uv
	uv sync --all-extras

run: ## Roda a API local com auto-reload (SQLite se DATABASE_URL estiver vazia)
	uv run alembic upgrade head
	uv run uvicorn app.main:app --reload --host 0.0.0.0 --port $${PORT:-8000}

test: ## Roda os testes
	uv run pytest

lint: ## Lint e checagem de formatação
	uv run ruff check .
	uv run ruff format --check .

fmt: ## Corrige o lint e formata
	uv run ruff check --fix .
	uv run ruff format .

migrate: ## Aplica as migrations (alembic upgrade head)
	uv run alembic upgrade head

migration: ## Gera migration a partir dos models: make migration m="add orders"
	uv run alembic revision --autogenerate -m "$(m)"

up: ## Sobe app + Postgres com docker compose
	docker compose up --build

down: ## Para o compose (use `docker compose down -v` para apagar o banco)
	docker compose down

smoke: ## Smoke test de uma instância: make smoke BASE_URL=https://x.up.railway.app API_KEY=...
	API_KEY=$(API_KEY) ./scripts/smoke_test.sh $(BASE_URL)

.PHONY: help install run test lint fmt migrate migration up down smoke
