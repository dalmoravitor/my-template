# app-template

Template de backend para projetos de dados, ML e IA: **FastAPI + Postgres**, camada de LLM
trocável (Anthropic, OpenAI ou mock), pipeline de ML clássico com scikit-learn, console web
sem build step, bot de Telegram opcional e deploy pronto para a Railway.

Um serviço de aplicação + um Postgres. Sem Redis, filas ou frameworks de frontend.

## Início rápido

Requer Python 3.12 e [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env
```
```bash
make install
```
```bash
make run
```

Abra http://localhost:8000/ (console) e http://localhost:8000/docs (Swagger).
Sem `DATABASE_URL` a app usa SQLite local; com Docker, `make up` sobe app + Postgres.
O provider de LLM padrão é `mock` (determinístico, sem chave).

## O que vem pronto

| Rota | Auth | Descrição |
|---|---|---|
| `GET /health` | — | Processo vivo |
| `GET /ready` | — | Banco acessível (healthcheck da Railway) |
| `POST /llm/complete` | key | Texto livre (`prompt` ou `messages`) |
| `POST /llm/extract` | key | Saída estruturada validada, com `schema_name` registrado ou `json_schema` inline |
| `GET /llm/schemas` | key | Schemas registrados |
| `POST /data/upload` | key | Upload de CSV → perfil (linhas, colunas, tipos, nulos) |
| `GET /data/datasets[/{id}]` | key | Datasets enviados |
| `POST /ml/train` | key | Treina e compara baseline, linear, Random Forest e HistGradientBoosting |
| `POST /ml/predict` | key | Previsões (e probabilidades) de um modelo salvo |
| `GET /ml/models[/{id}]` | key | Modelos e métricas |
| `POST /example/contact` | key | Exemplo de código de domínio (`app/domain/`) |

"key" = header `X-API-Key` igual a `APP_API_KEY`. Erros sempre no formato
`{"error": {"code": "...", "message": "..."}}`.

Exemplo:

```bash
curl -s localhost:8000/llm/extract -H "X-API-Key: $APP_API_KEY" -H 'Content-Type: application/json' -d '{"text": "Ana (ana@acme.com), da Acme", "schema_name": "contact"}'
```

## Estrutura

```
app/
  main.py          app, lifespan, middlewares, rotas
  config.py        Settings (variáveis de ambiente)
  db.py, models.py SQLAlchemy 2 (llm_calls, datasets, ml_models)
  services.py      casos de uso usados pelas rotas e pelo bot
  llm/             LLMClient + providers anthropic, openai, mock + registro de schemas
  ml/              pipeline (treino/comparação) e store (persistência no Postgres)
  routes/          health, llm, data, ml
  bots/telegram.py bot opcional (polling no mesmo processo)
  domain/          código específico do projeto (há um exemplo mínimo)
  static/          console web (HTML + JS puro)
migrations/        Alembic
scripts/           entrypoint.sh, smoke_test.sh, sample_data.csv (sintético)
docs/              DECISIONS.md, DEPLOY_RAILWAY.md, NEW_PROJECT.md
```

## Comandos

`make help` lista tudo. Principais: `make run`, `make test`, `make lint`, `make fmt`,
`make migrate`, `make migration m="..."`, `make up`, `make down`,
`make smoke BASE_URL=... API_KEY=...`.

Para rodar os testes contra Postgres (ex.: o do compose):
`TEST_DATABASE_URL=postgresql://app:app@localhost:5432/apptest uv run pytest`
(crie o banco `apptest` antes).

## Documentação

- [docs/NEW_PROJECT.md](docs/NEW_PROJECT.md) — clonar, renomear, configurar e onde pôr o código do projeto.
- [docs/DEPLOY_RAILWAY.md](docs/DEPLOY_RAILWAY.md) — deploy passo a passo e smoke test.
- [docs/DECISIONS.md](docs/DECISIONS.md) — decisões, motivos e alternativas descartadas.

## Segurança

- Nenhum segredo no repositório; tudo vem de variáveis de ambiente (`.env.example` lista todas).
- API key comparada em tempo constante; com `APP_API_KEY` vazia a API só abre em `dev`.
- Upload limitado por `MAX_UPLOAD_MB`; CORS desligado até definir `CORS_ORIGINS`.
- `llm_calls` guarda apenas o hash do prompt.
- **joblib/pickle executam código ao carregar.** A app só carrega artefatos que ela mesma
  salvou no banco; não crie rotas que carreguem modelos enviados por usuários.
