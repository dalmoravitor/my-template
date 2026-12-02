"""Use-case functions shared by the HTTP routes and the Telegram bot.

Routes stay thin (parse request -> call a service -> return response) and the bot calls
these same functions directly, without internal HTTP requests.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.errors import AppError
from app.llm.client import LLMClient, LLMResult
from app.llm.registry import SCHEMAS

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models import Dataset, MLModel

EXTRACT_SYSTEM_PROMPT = (
    "You extract structured data from the user's text. Use only information present in "
    "the text; use null (or an empty list) when something is missing."
)

# ---------- LLM ----------


def complete_text(
    llm: LLMClient,
    prompt: str | None = None,
    messages: list[dict[str, str]] | None = None,
    system: str | None = None,
    max_tokens: int | None = None,
) -> LLMResult:
    if not prompt and not messages:
        raise AppError("bad_request", "Send either 'prompt' or 'messages'.", 422)
    return llm.complete(messages or prompt, system=system, max_tokens=max_tokens)


def extract_from_text(
    llm: LLMClient,
    text: str,
    schema_name: str | None = None,
    json_schema: dict | None = None,
    instructions: str | None = None,
) -> dict[str, Any]:
    if bool(schema_name) == bool(json_schema):
        raise AppError("bad_request", "Send exactly one of 'schema_name' or 'json_schema'.", 422)
    system = EXTRACT_SYSTEM_PROMPT + (f"\n\n{instructions}" if instructions else "")
    if schema_name:
        model = SCHEMAS.get(schema_name)
        if model is None:
            known = ", ".join(sorted(SCHEMAS))
            raise AppError("unknown_schema", f"Unknown schema '{schema_name}'. Known: {known}", 404)
        return llm.extract(text, model, system=system).model_dump(mode="json")

    import jsonschema

    try:
        return llm.extract_json(text, json_schema, system=system)
    except jsonschema.SchemaError as exc:
        raise AppError("invalid_json_schema", f"Invalid JSON Schema: {exc.message}", 422) from exc


# ---------- Data / ML ----------
# The ML imports live inside the functions so the app still starts when the image is
# built without the `ml` extra (see the Dockerfile EXTRAS build arg).


def upload_csv(db: Session, filename: str, content: bytes) -> Dataset:
    import io

    import pandas as pd

    from app.ml import store
    from app.ml.pipeline import profile_dataframe

    if not content.strip():
        raise AppError("empty_file", "The uploaded file is empty.", 422)
    try:
        df = pd.read_csv(io.BytesIO(content))
    except Exception as exc:
        raise AppError("invalid_csv", f"Could not parse CSV: {str(exc)[:200]}", 422) from exc
    if df.empty or df.shape[1] == 0:
        raise AppError("empty_file", "The CSV has no rows or no columns.", 422)
    df.columns = [str(c).strip() for c in df.columns]
    return store.save_dataset(db, filename or "upload.csv", df, profile_dataframe(df))


def train_model(db: Session, dataset_id: int, target: str, name: str | None = None) -> MLModel:
    from app.config import get_settings
    from app.ml import store
    from app.ml.pipeline import train_and_compare

    dataset = store.get_dataset(db, dataset_id)
    limit = get_settings().ml_max_train_rows
    if dataset.n_rows > limit:
        raise AppError("dataset_too_large", f"Training is capped at {limit} rows.", 413)
    result = train_and_compare(store.dataset_to_frame(dataset), target)
    return store.save_model(
        db,
        name=name or f"{dataset.name}:{target}",
        dataset_id=dataset.id,
        task=result.task,
        target=target,
        algorithm=result.best_name,
        metrics=result.metrics,
        feature_columns=result.feature_columns,
        artifact=store.serialize_pipeline(result.pipeline),
    )


def predict_records(
    db: Session, model_id: int, records: list[dict[str, Any]]
) -> tuple[list, list[dict] | None]:
    import pandas as pd

    from app.ml import pipeline, store

    model = store.get_model(db, model_id)
    expected = list(model.feature_columns)
    missing = sorted({c for c in expected if not any(c in r for r in records)})
    if missing:
        raise AppError("missing_features", f"Records are missing columns: {missing}", 422)
    # Unknown extra keys are ignored; a key absent from one record becomes NaN (imputed).
    X = pd.DataFrame(records).reindex(columns=expected)
    return pipeline.predict(store.load_pipeline(model), model.task, X)
