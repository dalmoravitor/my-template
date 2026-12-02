# Começando um projeto a partir do template

## 1. Clonar e renomear

```bash
git clone <url-do-template> meu-projeto
```
```bash
cd meu-projeto && rm -rf .git && git init
```

Renomeie em três lugares:
- `pyproject.toml` → `name = "meu-projeto"` e `description`;
- `app/config.py` → `app_name: str = "meu-projeto"` (aparece nos logs e no título do `/docs`);
- `README.md` → título e descrição.

Depois rode `uv lock` (o nome do projeto fica no `uv.lock`).

## 2. Configurar

```bash
cp .env.example .env
```
```bash
make install
```
```bash
make test
```
```bash
make run
```

Sem `DATABASE_URL`, a app usa SQLite (`./local.db`). Para Postgres local: `make up`
(app + banco via docker compose) ou aponte `DATABASE_URL` para um Postgres seu.
Abra http://localhost:8000/ (console) e http://localhost:8000/docs.

## 3. Onde colocar o código do projeto

Tudo que é específico do projeto vai em **`app/domain/`**. O resto do template é
infraestrutura genérica e, idealmente, muda pouco.

| O que | Onde | Como |
|---|---|---|
| Schemas para extração com LLM | `app/domain/*.py` | `@register_schema("nome")` numa classe Pydantic; usável em `/llm/extract` com `schema_name`. |
| Regras de negócio | `app/domain/*.py` | Funções simples que recebem `db`/`llm` e usam `app.services`. |
| Rotas | `app/domain/*.py` | Um `APIRouter` com `dependencies=[Depends(require_api_key)]`; adicione-o à lista `routers` em `app/domain/__init__.py`. |
| Tabelas | `app/domain/models.py` | Classes herdando de `app.db.Base`; importe o módulo em `migrations/env.py` e rode `make migration m="descricao"`. |
| Prompts | junto da função que os usa | Constantes de texto; o `LLMClient` cuida de provedor, retries e log. |
| Testes | `tests/test_<algo>.py` | Use as fixtures `client` e `auth` do `conftest.py`; o LLM é o `mock` por padrão. |

O exemplo `app/domain/example.py` mostra os três primeiros itens (schema `contact`, função
`extract_contact` e rota `POST /example/contact`). Apague-o quando tiver o seu código e tire
`example.router` de `app/domain/__init__.py` (ajuste também `tests/test_llm.py` e o
`scripts/smoke_test.sh`, que usam o schema `contact`).

### Exemplo mínimo

```python
# app/domain/tickets.py
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app import services
from app.llm.client import LLMClient, get_llm_client
from app.llm.registry import register_schema
from app.security import require_api_key


@register_schema("ticket")
class Ticket(BaseModel):
    category: str = Field(description="billing, bug or other")
    urgent: bool


router = APIRouter(prefix="/tickets", dependencies=[Depends(require_api_key)])


@router.post("/classify", response_model=Ticket)
def classify(text: str, llm: LLMClient = Depends(get_llm_client)):
    return services.extract_from_text(llm, text, schema_name="ticket")
```

E em `app/domain/__init__.py`: `from app.domain import example, tickets` e
`routers = [example.router, tickets.router]`.

## 4. Escolher o LLM

Em `.env`: `LLM_PROVIDER=anthropic` ou `openai`, `LLM_MODEL=<id do modelo>` (consulte a página
de modelos do provedor; o template não fixa nomes) e a chave correspondente. Para chamar no
código:

```python
from app.llm.client import get_llm_client

llm = get_llm_client()
texto = llm.complete("Resuma: ...").text
ticket = llm.extract("Meu boleto venceu e não consigo pagar", Ticket)
```

Para trocar de provedor, mude só as variáveis. Para outro provedor, crie
`app/llm/<nome>_provider.py` com `generate()` e `is_retryable()` (veja `mock_provider.py`)
e registre em `build_provider()` (`app/llm/client.py`).

## 5. Dependências

- Adicionar: `uv add <pacote>` (ou `uv add --optional ml <pacote>` para um extra).
- O `uv.lock` vai para o git. O Dockerfile instala com `--frozen`.
- Imagem sem algum extra: `docker build --build-arg EXTRAS="llm" .`.

## 6. Deploy

Siga `docs/DEPLOY_RAILWAY.md`. Antes, confira:
- [ ] `make lint` e `make test` passam;
- [ ] nenhum `.env`, dado real ou artefato no git (`git status`);
- [ ] decisões novas anotadas em `docs/DECISIONS.md`.
