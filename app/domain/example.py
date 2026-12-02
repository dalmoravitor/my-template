"""Minimal example of project-specific code. Replace or delete it in a new project.

It shows the three usual extension points:
1. a Pydantic schema registered for `/llm/extract` (usable as `schema_name="contact"`);
2. a small domain function that uses the shared services;
3. a router, included by app/main.py through `app.domain.routers`.

Project tables also go in this package (e.g. `app/domain/models.py`, subclassing
`app.db.Base`); import them in `migrations/env.py` and run `make migration`.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app import services
from app.llm.client import LLMClient, get_llm_client
from app.llm.registry import register_schema
from app.security import require_api_key


@register_schema("contact")
class ContactInfo(BaseModel):
    name: str | None = Field(description="Person's full name")
    email: str | None = Field(description="Email address")
    company: str | None = Field(description="Company or organization")


def extract_contact(llm: LLMClient, text: str) -> ContactInfo:
    data = services.extract_from_text(llm, text, schema_name="contact")
    return ContactInfo.model_validate(data)


router = APIRouter(prefix="/example", tags=["example"], dependencies=[Depends(require_api_key)])


class ContactRequest(BaseModel):
    text: str = Field(min_length=1)


@router.post("/contact", response_model=ContactInfo)
def contact(req: ContactRequest, llm: LLMClient = Depends(get_llm_client)):
    return extract_contact(llm, req.text)
