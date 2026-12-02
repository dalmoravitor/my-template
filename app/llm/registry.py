"""Named Pydantic schemas that `/llm/extract` can use via `schema_name`.

Register project schemas with the decorator (see app/domain/example.py):

    @register_schema("invoice")
    class Invoice(BaseModel): ...
"""

from pydantic import BaseModel, Field

SCHEMAS: dict[str, type[BaseModel]] = {}


def register_schema(name: str):
    def decorator(model: type[BaseModel]) -> type[BaseModel]:
        SCHEMAS[name] = model
        return model

    return decorator


@register_schema("summary")
class TextSummary(BaseModel):
    """Generic built-in schema, handy for smoke tests."""

    title: str = Field(description="A short title for the text")
    summary: str = Field(description="One or two sentences summarizing the text")
    keywords: list[str] = Field(description="Up to five keywords")
    language: str = Field(description="ISO 639-1 language code of the text")
