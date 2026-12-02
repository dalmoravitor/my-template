# Deploy na Railway

Tempo estimado: 10 minutos. Resultado: a API + um Postgres gerenciado, com domínio público.

O que a Railway vai usar do repositório:
- `Dockerfile` — a imagem (a Railway usa automaticamente um `Dockerfile` na raiz);
- `railway.json` — builder Dockerfile, healthcheck em `/ready`, reinício em caso de falha;
- `scripts/entrypoint.sh` — roda `alembic upgrade head` e inicia o Uvicorn na porta `PORT`
  (a Railway injeta `PORT`; a app escuta em `0.0.0.0:$PORT`).

## Pré-requisitos

- Conta na Railway e o repositório no GitHub (privado funciona).
- Uma API key gerada para a app:
  ```bash
  python -c "import secrets; print(secrets.token_urlsafe(32))"
  ```
- Opcional: chave da Anthropic ou da OpenAI e o ID do modelo que você quer usar (pegue o ID
  na página de modelos do provedor; sem isso, use `LLM_PROVIDER=mock`).

## Passo a passo (painel)

1. **Criar o projeto.** No painel da Railway: *New Project* → *Deploy from GitHub repo* →
   escolha o repositório. Isso cria um serviço da app (o primeiro deploy pode falhar por falta
   de `DATABASE_URL`; é esperado — o entrypoint recusa subir em `prod` sem banco).

2. **Adicionar o Postgres.** No canvas do projeto: *+ New* (ou *Create*) → *Database* →
   *PostgreSQL*. O serviço criado se chama `Postgres` por padrão.

3. **Variáveis do serviço da app** (aba *Variables* do serviço da app, não do Postgres).
   Use o *Raw Editor* e cole, ajustando os valores:
   ```
   DATABASE_URL=${{Postgres.DATABASE_URL}}
   APP_ENV=prod
   APP_API_KEY=<a chave gerada acima>
   LLM_PROVIDER=mock
   LLM_MODEL=mock
   LOG_LEVEL=INFO
   CORS_ORIGINS=
   MAX_UPLOAD_MB=10
   ```
   - `${{Postgres.DATABASE_URL}}` é uma **variável de referência**: a Railway substitui pelo
     valor do serviço `Postgres` (URL da rede privada). Se você renomeou o serviço do banco,
     troque `Postgres` pelo nome dele. Não use `DATABASE_PUBLIC_URL` aqui.
   - A app aceita `postgres://`/`postgresql://` e converte para o driver psycopg 3.
   - Para um LLM real: `LLM_PROVIDER=anthropic` (ou `openai`), `LLM_MODEL=<id do modelo>` e
     `ANTHROPIC_API_KEY=...` (ou `OPENAI_API_KEY=...`).
   - Telegram (opcional): `TELEGRAM_BOT_TOKEN=...` e, se quiser restringir,
     `TELEGRAM_ALLOWED_IDS=123,456`. Mantenha 1 réplica com o bot ligado.
   - Não defina `PORT`: a Railway injeta.

   Ao salvar, a Railway faz um novo deploy.

4. **Conferir build e healthcheck.** Em *Deployments*, os logs devem mostrar
   `Applying database migrations...`, `Running upgrade -> 0001` e `Starting server`.
   O deploy só fica ativo quando `GET /ready` responde 200 (banco acessível).

5. **Domínio público.** No serviço da app: *Settings* → *Networking* → *Generate Domain*.
   Se pedir a porta de destino, informe a mesma que aparece no log `Starting server on 0.0.0.0:<porta>`.
   Você recebe algo como `https://<nome>.up.railway.app`.

6. **Smoke test** (da sua máquina, na raiz do repositório):
   ```bash
   API_KEY=<a chave> ./scripts/smoke_test.sh https://<nome>.up.railway.app
   ```
   Saída esperada: `All 7 checks passed.` O teste sobe o CSV sintético
   `scripts/sample_data.csv`, treina e faz uma previsão (cria 1 dataset e 1 modelo no banco).
   Com provider real, a etapa `/llm/extract` gasta alguns tokens.

7. Abra `https://<nome>.up.railway.app/` (console web) e `/docs` (Swagger).

## Alternativa: CLI da Railway

```bash
railway login
```
```bash
railway link
```
```bash
railway add --database postgres
```
```bash
railway variable set 'DATABASE_URL=${{Postgres.DATABASE_URL}}' APP_ENV=prod APP_API_KEY=<chave>
```
```bash
railway up --detach
```
```bash
railway domain
```
Use aspas simples na referência para o shell não interpretar `${{...}}`. Se o projeto tiver
mais de um serviço, selecione o serviço da app antes (`railway service`) — confira as opções
com `railway variable set --help`, pois a CLI muda com frequência.

## Se o `railway.json` for ignorado

A Railway anunciou a descontinuação do *Config as Code* (`railway.json`/`railway.toml`) em
favor do *Infrastructure as Code* em TypeScript (`.railway/railway.ts`, em beta). Se as
configurações do arquivo não aparecerem no serviço, defina o mesmo pelo painel
(*Settings* do serviço da app):
- **Builder:** Dockerfile (detectado automaticamente pelo `Dockerfile` na raiz);
- **Healthcheck Path:** `/ready` — timeout de 120 s;
- **Restart Policy:** On Failure, 5 tentativas.

## Problemas comuns

| Sintoma | Causa provável |
|---|---|
| Log `ERROR: DATABASE_URL is not set` | Variável ausente no serviço da app, ou referência com nome errado do serviço do banco. |
| Healthcheck falha / `/ready` 503 | Banco inacessível: confira `DATABASE_URL` e se o Postgres está no mesmo projeto/ambiente. |
| Rotas protegidas respondem 503 `auth_not_configured` | `APP_API_KEY` vazia em `APP_ENV=prod`. |
| `llm_not_configured` | `LLM_PROVIDER` real sem a chave do provedor. |
| `llm_provider_error` | Chave inválida, ID de modelo errado ou cota; veja o erro em `llm_calls.error` e nos logs. |
| Bot não responde / `Conflict: terminated by other getUpdates` | Mais de uma réplica/worker fazendo polling; use 1 réplica e `WEB_CONCURRENCY=1`. |
| Dados somem após redeploy | Algo foi salvo em disco: aqui tudo vai para o Postgres; mantenha assim. |

## Custos e operação

- Logs em JSON (`APP_ENV=prod`) com `request_id`; o header `X-Request-ID` volta em toda resposta.
- Consulte o uso de LLM direto no banco, ex.:
  `select provider, model, count(*), sum(input_tokens), sum(output_tokens) from llm_calls group by 1, 2;`
- Backups: ative/consulte os backups do serviço Postgres na Railway.
