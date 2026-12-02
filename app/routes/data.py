from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy.orm import Session

from app import services
from app.config import Settings, get_settings
from app.db import get_db
from app.errors import AppError
from app.ml import store
from app.schemas import DatasetOut
from app.security import require_api_key

router = APIRouter(prefix="/data", tags=["data"], dependencies=[Depends(require_api_key)])


@router.post("/upload", response_model=DatasetOut, status_code=201)
def upload(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """Upload a CSV (multipart field `file`). Returns the dataset id and its profile."""
    # Lê no máximo limite+1 bytes: suficiente para detectar arquivo grande demais
    # sem carregá-lo inteiro na memória.
    content = file.file.read(settings.max_upload_bytes + 1)
    if len(content) > settings.max_upload_bytes:
        raise AppError("file_too_large", f"Max upload size is {settings.max_upload_mb} MB.", 413)
    return services.upload_csv(db, file.filename or "upload.csv", content)


@router.get("/datasets", response_model=list[DatasetOut])
def list_datasets(db: Session = Depends(get_db)):
    return store.list_datasets(db)


@router.get("/datasets/{dataset_id}", response_model=DatasetOut)
def get_dataset(dataset_id: int, db: Session = Depends(get_db)):
    return store.get_dataset(db, dataset_id)
