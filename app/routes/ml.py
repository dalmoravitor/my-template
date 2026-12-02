from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import services
from app.db import get_db
from app.ml import store
from app.schemas import ModelOut, PredictRequest, PredictResponse, TrainRequest
from app.security import require_api_key

router = APIRouter(prefix="/ml", tags=["ml"], dependencies=[Depends(require_api_key)])


@router.post("/train", response_model=ModelOut, status_code=201)
def train(req: TrainRequest, db: Session = Depends(get_db)):
    """Train and compare models synchronously; the best one is saved and returned.

    A plain `def` endpoint runs in FastAPI's thread pool, so a long training does not
    block other requests (see docs/DECISIONS.md for why this is not a background job).
    """
    return services.train_model(db, req.dataset_id, req.target, req.name)


@router.post("/predict", response_model=PredictResponse)
def predict(req: PredictRequest, db: Session = Depends(get_db)):
    preds, probas = services.predict_records(db, req.model_id, req.records)
    return PredictResponse(model_id=req.model_id, predictions=preds, probabilities=probas)


@router.get("/models", response_model=list[ModelOut])
def list_models(db: Session = Depends(get_db)):
    return store.list_models(db)


@router.get("/models/{model_id}", response_model=ModelOut)
def get_model(model_id: int, db: Session = Depends(get_db)):
    return store.get_model(db, model_id)
