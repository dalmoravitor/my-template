# Decisões

Registro das escolhas feitas ao montar o template: decisão, motivo e a alternativa descartada.
Ao mudar algo estrutural num projeto derivado, acrescente uma entrada aqui.

## Arquitetura

**1. Um processo (Uvicorn), sem Gunicorn.**
Motivo: a Railway escala por réplicas, não por workers dentro do container; um processo também
mantém o bot do Telegram (polling) com uma única instância, como o Telegram exige.
`WEB_CONCURRENCY` permite subir workers do Uvicorn se o bot estiver desligado.
Descartado: Gunicorn + workers Uvicorn (mais uma dependência, e cada worker iniciaria o bot).

**2. SQLAlchemy síncrono e rotas `def`.**
Motivo: código mais parecido com Flask; o FastAPI roda rotas `def` num thread pool, então
chamadas bloqueantes (banco, sklearn, SDKs) não travam o event loop.
Descartado: SQLAlchemy async + `asyncpg` (mais conceitos, ganho irrelevante nesta escala).

**3. Uma camada fina de serviços (`app/services.py`).**
Motivo: rotas HTTP e bot do Telegram chamam as mesmas funções, sem requisições HTTP internas.
Descartado: repositórios/unit of work/injeção elaborada (camadas demais para um template).

**4. Extras opcionais detectados em tempo de execução.**
`ml`, `llm` e `bot` são imports tardios; se o extra `ml` não estiver instalado, as rotas
`/data` e `/ml` simplesmente não são registradas. Permite imagem enxuta via `EXTRAS`.
Descartado: um pacote por funcionalidade (complexidade de empacotamento).

## Banco

**5. Linhas de CSV guardadas como JSON (JSONB no Postgres) na própria tabela `datasets`.**
Motivo: o disco da Railway é efêmero, então tudo precisa ficar no Postgres; uma coluna JSON
evita DDL dinâmico, funciona igual no SQLite de testes e cabe no limite de upload (10 MB padrão).
Descartado: uma tabela por dataset (DDL em tempo de execução, migrations confusas, nomes de
colunas arbitrários) e arquivos em disco/volume (efêmero sem volume; mais uma peça de infra).
Limite: para dados de centenas de MB, use tabelas próprias em `app/domain/` ou um storage externo.

**6. Artefatos de modelo em `bytea` (`LargeBinary`) via joblib.**
Motivo: sobrevive a redeploys sem volume. Os pipelines comprimidos têm centenas de KB.
Descartado: disco local (some no redeploy) e S3 (dependência extra).

**7. `DATABASE_URL` normalizada para `postgresql+psycopg://`; vazio => SQLite local.**
Em `APP_ENV=prod` o entrypoint recusa subir sem `DATABASE_URL`, para não cair silenciosamente
no SQLite efêmero do container.

**8. Migrations rodam no entrypoint (`alembic upgrade head`) antes do servidor.**
Motivo: mesmo comando local, no compose e na Railway. Com várias réplicas, o Alembic usa
transação no Postgres, mas para muitas réplicas prefira o pre-deploy command da Railway.

## LLM

**9. Saída estruturada nativa de cada provedor, conferida na documentação/SDK atuais.**
- Anthropic (SDK `anthropic` 2.x): `messages.create(..., output_config={"format": {"type": "json_schema", "schema": ...}})`.
  O parâmetro antigo `output_format` está obsoleto.
- OpenAI (SDK `openai` 3.x): Responses API, `responses.create(..., text={"format": {"type": "json_schema", "name", "schema", "strict": True}})`.
- O schema é "strictificado" (`additionalProperties: false`, todas as propriedades em `required`);
  campos opcionais do Pydantic viram `X | None`, então o modelo pode responder `null`.
- A resposta é sempre validada localmente (Pydantic ou `jsonschema`) e, se falhar, o modelo
  recebe a própria resposta + o erro e tenta de novo (até 2 vezes).
Descartado: tool calling forçado (modelos recentes da Anthropic recusam `tool_choice` forçado)
e os helpers `.parse()` dos SDKs (não cobrem JSON Schema arbitrário de forma uniforme).

**10. Retries próprios (backoff exponencial com jitter) e retries dos SDKs desligados.**
Motivo: comportamento idêntico nos dois provedores e testável (função `sleep` injetável).
Reintenta 429, 5xx e erros de conexão/timeout; 4xx falham na hora.

**11. Nenhum nome de modelo no código.** `LLM_MODEL` vem do ambiente; o padrão é `mock`.
Não foram adicionados parâmetros específicos de modelo (thinking, effort, fallbacks), pois
variam por modelo; adicione em `anthropic_provider.py`/`openai_provider.py` se precisar.

**12. `llm_calls` guarda só o hash SHA-256 das mensagens**, tokens, latência e erro resumido.
Nunca o prompt nem chaves. Uma falha ao gravar o log não derruba a requisição.

## ML

**13. Treino síncrono, com limite de linhas (`ML_MAX_TRAIN_ROWS`).**
Motivo: com os limites de upload padrão o treino leva segundos (400 linhas: ~2 s); a rota roda
no thread pool, sem bloquear outras requisições. Status em background exigiria tabela de jobs
e lidaria mal com restart do container (tarefas em memória se perdem).
Quando precisar de treinos longos: tabela `training_jobs` + `BackgroundTasks` ou um worker.

**14. Seleção do melhor modelo:** F1 macro (classificação) ou RMSE (regressão) no hold-out de
20% (`random_state=42`, estratificado quando cada classe tem ≥ 2 exemplos). O artefato final é
o mesmo pipeline re-treinado com todas as linhas; as métricas reportadas são do hold-out.

**15. Importância de features por permutação** no hold-out, por coluna original.
Funciona para qualquer modelo (inclusive HistGradientBoosting, que não tem
`feature_importances_`). Descartado: `feature_importances_`/coeficientes (só alguns modelos,
e por coluna one-hot).

**16. Classificação vs. regressão:** alvo não numérico/booleano => classificação; inteiro com
até 20 valores distintos => classificação; resto => regressão.

**17. Risco do joblib/pickle.** `joblib.load` executa código arbitrário embutido no arquivo.
A app só carrega artefatos que ela mesma serializou e gravou em `ml_models`; não existe rota
para enviar arquivo de modelo. Não adicione uma sem assinatura/verificação.

## Segurança e API

**18. API key por header `X-API-Key`, comparada com `hmac.compare_digest`.**
Protege LLM, upload, treino e também as leituras de `/data` e `/ml` (podem conter dados
sensíveis). `/health`, `/ready`, `/` e `/docs` são públicos. Com `APP_API_KEY` vazia a API só
abre em `APP_ENV=dev`/`test`; em `prod` responde 503.

**19. Frontend em um único HTML com JS puro**, chave guardada só em memória (some ao recarregar).
Descartado: frameworks e `localStorage` (a chave ficaria persistida no navegador).

## Infra e dependências

**20. `uv` instalado via `pip` (versão fixa) no Dockerfile**, em vez de `COPY --from ghcr.io/astral-sh/uv`.
Motivo: funciona em qualquer rede que alcance o PyPI (o ghcr estava bloqueado no ambiente de
criação). Descartado: imagem do ghcr (outro registry a liberar/confiar).

**21. `httpx` < 0.29 no extra `dev`.** O `python-telegram-bot` 22.x exige `httpx<0.29`; o
`httpx` só é usado pelo `TestClient`.

**22. `railway.json` (Config as Code) mantido, com plano B documentado.**
A Railway anunciou a descontinuação do Config as Code em favor do IaC em TypeScript
(`.railway/railway.ts`, em beta). O `railway.json` foi mantido por ser o pedido e por ser
simples; `docs/DEPLOY_RAILWAY.md` explica como configurar o mesmo pelo painel caso ele seja
ignorado. Descartado por ora: `.railway/railway.ts` (API em beta e sem exemplo verificado de
build por Dockerfile).

**23. Postgres 18 no compose** (`postgres:18-alpine`), volume em `/var/lib/postgresql`
(layout novo das imagens 18+).
