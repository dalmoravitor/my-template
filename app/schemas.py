"""Pydantic request/response models for the HTTP API."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# ---------- LLM ----------


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class CompleteRequest(BaseModel):
    # Ou um `prompt` simples, ou uma lista `messages` completa.
    prompt: str | None = None
    messages: list[ChatMessage] | None = None
    system: str | None = None
    max_tokens: int | None = Field(default=None, ge=1)


class CompleteResponse(BaseModel):
    text: str
    provider: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class ExtractRequest(BaseModel):
    text: str = Field(min_length=1)
    # Exatamente um dos dois: nome de um schema registrado ou um JSON Schema inline.
    schema_name: str | None = None
    json_schema: dict[str, Any] | None = None
    instructions: str | None = None


class ExtractResponse(BaseModel):
    data: dict[str, Any]
    schema_name: str | None = None
    provider: str
    model: str


# ---------- Data / ML ----------


class ColumnProfile(BaseModel):
    name: str
    dtype: str
    n_missing: int
    n_unique: int


class DatasetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    n_rows: int
    columns: dict[str, str]
    profile: dict[str, Any]
    created_at: datetime


class TrainRequest(BaseModel):
    dataset_id: int
    target: str
    name: str | None = None


class ModelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    dataset_id: int | None
    task: str
    target: str
    algorithm: str
    metrics: dict[str, Any]
    feature_columns: dict[str, str]
    created_at: datetime


class PredictRequest(BaseModel):
    model_id: int
    records: list[dict[str, Any]] = Field(min_length=1, max_length=10_000)


class PredictResponse(BaseModel):
    model_id: int
    predictions: list[Any]
    probabilities: list[dict[str, float]] | None = None
