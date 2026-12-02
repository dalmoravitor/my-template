"""Persistence of datasets and trained models in the database.

SECURITY: `joblib.load` (like `pickle.load`) can execute arbitrary code embedded in the
file. This module only loads artifacts that the app itself serialized and stored in the
`ml_models` table; there is deliberately no endpoint to upload a model file. Never
point `load_pipeline` at bytes that came from a user or from outside the app.
"""

from __future__ import annotations

import io
import json
from collections import OrderedDict

import joblib
import pandas as pd
from sklearn.pipeline import Pipeline
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Dataset, MLModel

_CACHE_SIZE = 8
_pipeline_cache: OrderedDict[int, Pipeline] = OrderedDict()


# ---------- datasets ----------


def save_dataset(db: Session, name: str, df: pd.DataFrame, profile: dict) -> Dataset:
    # `to_json` converte NaN -> null e tipos numpy -> números JSON de uma vez.
    records = json.loads(df.to_json(orient="records", date_format="iso"))
    dataset = Dataset(
        name=name,
        columns={str(c): str(df[c].dtype) for c in df.columns},
        n_rows=len(df),
        profile=profile,
        records=records,
    )
    db.add(dataset)
    db.commit()
    db.refresh(dataset)
    return dataset


def get_dataset(db: Session, dataset_id: int) -> Dataset:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise AppError("not_found", f"Dataset {dataset_id} not found.", 404)
    return dataset


def list_datasets(db: Session) -> list[Dataset]:
    return list(db.scalars(select(Dataset).order_by(Dataset.id.desc())))


def dataset_to_frame(dataset: Dataset) -> pd.DataFrame:
    return pd.DataFrame(dataset.records, columns=list(dataset.columns))


# ---------- models ----------


def serialize_pipeline(pipe: Pipeline) -> bytes:
    buf = io.BytesIO()
    joblib.dump(pipe, buf, compress=3)
    return buf.getvalue()


def save_model(db: Session, **fields) -> MLModel:
    model = MLModel(**fields)
    db.add(model)
    db.commit()
    db.refresh(model)
    return model


def get_model(db: Session, model_id: int) -> MLModel:
    model = db.get(MLModel, model_id)
    if model is None:
        raise AppError("not_found", f"Model {model_id} not found.", 404)
    return model


def list_models(db: Session) -> list[MLModel]:
    # Não carrega a coluna do artefato (pode ser grande) nas listagens.
    from sqlalchemy.orm import defer

    stmt = select(MLModel).options(defer(MLModel.artifact)).order_by(MLModel.id.desc())
    return list(db.scalars(stmt))


def load_pipeline(model: MLModel) -> Pipeline:
    """Deserialize a stored artifact (see the SECURITY note at the top of this file).
    Keeps a small in-memory LRU cache so repeated predictions do not reload it."""
    if model.id in _pipeline_cache:
        _pipeline_cache.move_to_end(model.id)
        return _pipeline_cache[model.id]
    pipe = joblib.load(io.BytesIO(model.artifact))
    _pipeline_cache[model.id] = pipe
    if len(_pipeline_cache) > _CACHE_SIZE:
        _pipeline_cache.popitem(last=False)
    return pipe
