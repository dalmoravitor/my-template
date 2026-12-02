# CLAUDE.md

Template de backend (FastAPI + Postgres) para projetos de dados, ML e IA. Deploy na Railway.
Converse e comente o código em português; código, nomes, commits e docstrings em inglês.

## Comandos

- `make install` — `uv sync --all-extras` (Python 3.12, uv; `uv.lock` versionado)
- `make run` — migrations + uvicorn com reload (SQLite se `DATABASE_URL` vazia)
- `make test` / `make lint` / `make fmt` — pytest, ruff check + format
- `make migration m="..."` — autogenerate do Alembic; revise o arquivo gerado
- `make up` / `make down` — app + Postgres via docker compose
- `API_KEY=... ./scripts/smoke_test.sh <url>` — smoke test de uma instância no ar
- Testes contra Postgres: `TEST_DATABASE_URL=postgresql://... uv run pytest`

Antes de concluir qualquer mudança: `uv run ruff check .`, `uv run ruff format --check .`
e `uv run pytest` precisam passar.

## Mapa

- `app/main.py` — create_app, lifespan (bot), middleware de request id, routers
- `app/config.py` — Settings via env; `normalize_database_url`
- `app/services.py` — casos de uso compartilhados por rotas e bot (sem HTTP interno)
- `app/llm/client.py` — `LLMClient` (complete/extract/extract_json), retries, log em `llm_calls`
- `app/llm/*_provider.py` — adaptadores; `registry.py` — schemas nomeados para `/llm/extract`
- `app/ml/pipeline.py` — perfil, detecção de tarefa, treino/comparação, métricas
- `app/ml/store.py` — datasets (JSON) e modelos (joblib em `bytea`) no banco
- `app/domain/` — código específico do projeto; `routers` é incluído pelo main
- `docs/DECISIONS.md` — registre aqui toda decisão estrutural nova

## Convenções

- Rotas finas: validam com Pydantic (`app/schemas.py`), chamam `services`, devolvem schema.
- Erros: levante `AppError(code, message, status)`; o handler global gera
  `{"error": {"code", "message"}}`. Nunca exponha stack trace.
- Rotas que escrevem, gastam ou leem dados: `dependencies=[Depends(require_api_key)]`.
- Rotas síncronas (`def`) e SQLAlchemy síncrono; sessão via `Depends(get_db)`.
- Extras opcionais (`ml`, `llm`, `bot`): import dentro da função, nunca no topo de módulos
  carregados sempre (a imagem pode ser gerada sem eles).
- Tabelas novas: herde de `app.db.Base`, importe em `migrations/env.py`, gere migration.
- Testes usam SQLite temporário e o provider `mock`; troque o LLM com
  `app.dependency_overrides[get_llm_client]`.

## Cuidados

- Não commitar `.env`, dados reais nem artefatos de modelo.
- Nunca carregar com joblib/pickle bytes que não foram gerados pela própria app.
- Nomes de modelos de LLM só via `LLM_MODEL`; não fixe no código. Antes de mudar chamadas
  dos SDKs (`anthropic`, `openai`), confira a documentação atual.
- `llm_calls` guarda só o hash do prompt; não registre prompt, resposta ou chaves.
- Disco da Railway é efêmero: persista tudo no Postgres.
- Com o bot do Telegram ativo, rode 1 processo/réplica (polling único por token).
- Sem Redis, filas, Celery ou frameworks de frontend: mantenha um serviço + um Postgres.
