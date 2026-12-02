from fastapi import APIRouter, Depends

from app import services
from app.llm.client import LLMClient, get_llm_client
from app.llm.registry import SCHEMAS
from app.schemas import CompleteRequest, CompleteResponse, ExtractRequest, ExtractResponse
from app.security import require_api_key

# `dependencies=[...]` aplica a checagem de API key a todas as rotas deste router.
router = APIRouter(prefix="/llm", tags=["llm"], dependencies=[Depends(require_api_key)])


@router.get("/schemas")
def list_schemas() -> dict:
    """Names and JSON Schemas usable as `schema_name` in /llm/extract."""
    return {name: model.model_json_schema() for name, model in SCHEMAS.items()}


@router.post("/complete", response_model=CompleteResponse)
def complete(req: CompleteRequest, llm: LLMClient = Depends(get_llm_client)):
    # O FastAPI injeta `llm` chamando get_llm_client(); os testes substituem essa função.
    messages = [m.model_dump() for m in req.messages] if req.messages else None
    result = services.complete_text(llm, req.prompt, messages, req.system, req.max_tokens)
    return CompleteResponse(
        text=result.text,
        provider=llm.provider.name,
        model=llm.model,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
    )


@router.post("/extract", response_model=ExtractResponse)
def extract(req: ExtractRequest, llm: LLMClient = Depends(get_llm_client)):
    data = services.extract_from_text(
        llm, req.text, req.schema_name, req.json_schema, req.instructions
    )
    return ExtractResponse(
        data=data, schema_name=req.schema_name, provider=llm.provider.name, model=llm.model
    )
