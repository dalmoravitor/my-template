import io

import pandas as pd
import pytest

from app.errors import AppError
from app.ml.pipeline import detect_task, profile_dataframe, train_and_compare
from app.ml.store import load_pipeline, serialize_pipeline
from tests.synthetic import make_classification_frame, make_regression_frame


def test_detect_task():
    assert detect_task(pd.Series(["a", "b"])) == "classification"
    assert detect_task(pd.Series([0, 1, 1, 0])) == "classification"
    assert detect_task(pd.Series([1.5, 2.25, 3.1, 4.7] * 10)) == "regression"


def test_profile():
    p = profile_dataframe(make_classification_frame(100))
    assert p["n_rows"] == 100
    income = next(c for c in p["columns"] if c["name"] == "income")
    assert income["n_missing"] == 5


def test_imbalanced_classification_pipeline():
    df = make_classification_frame()
    assert df["churn"].mean() < 0.3  # desbalanceado de fato
    result = train_and_compare(df, "churn")
    assert result.task == "classification"
    assert set(result.results) == {
        "baseline",
        "logistic_regression",
        "random_forest",
        "hist_gradient_boosting",
    }
    best = result.results[result.best_name]
    for key in ("accuracy", "f1_macro", "roc_auc", "pr_auc", "confusion_matrix"):
        assert key in best
    # Modelos balanceados precisam superar o baseline de classe majoritária no F1 macro.
    assert best["f1_macro"] > result.results["baseline"]["f1_macro"]
    assert result.best_name != "baseline"
    assert result.feature_importance and "feature" in result.feature_importance[0]
    assert set(result.feature_columns) == {"age", "income", "plan", "region"}


def test_training_is_reproducible():
    df = make_classification_frame(200)
    a = train_and_compare(df, "churn")
    b = train_and_compare(df, "churn")
    assert a.results == b.results


def test_regression_pipeline():
    result = train_and_compare(make_regression_frame(), "price")
    assert result.task == "regression"
    best = result.results[result.best_name]
    assert {"mae", "rmse", "r2"} <= set(best)
    assert best["r2"] > 0.8


def test_artifact_roundtrip_predicts_with_unseen_category():
    df = make_classification_frame(200)
    result = train_and_compare(df, "churn")

    class Fake:  # se comporta como uma linha de MLModel
        id = -1
        artifact = serialize_pipeline(result.pipeline)

    pipe = load_pipeline(Fake())
    X = pd.DataFrame([{"age": 30, "income": None, "plan": "enterprise", "region": "north"}])
    assert pipe.predict(X).shape == (1,)


@pytest.mark.parametrize("target,code", [("nope", "unknown_target"), ("region", None)])
def test_bad_targets(target, code):
    df = make_classification_frame(100)
    if code:
        with pytest.raises(AppError) as exc:
            train_and_compare(df, target)
        assert exc.value.code == code
    else:
        assert train_and_compare(df, target).task == "classification"


# ---------- HTTP end to end ----------


def _csv_bytes(df: pd.DataFrame) -> bytes:
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    return buf.getvalue().encode()


def test_upload_train_predict_end_to_end(client, auth):
    df = make_classification_frame()
    r = client.post(
        "/data/upload", files={"file": ("churn.csv", _csv_bytes(df), "text/csv")}, headers=auth
    )
    assert r.status_code == 201, r.text
    ds = r.json()
    assert ds["n_rows"] == len(df) and ds["profile"]["n_columns"] == 5

    r = client.post("/ml/train", json={"dataset_id": ds["id"], "target": "churn"}, headers=auth)
    assert r.status_code == 201, r.text
    model = r.json()
    assert model["task"] == "classification" and "models" in model["metrics"]

    records = df.drop(columns=["churn"]).head(3).to_dict(orient="records")
    records = [{k: (None if pd.isna(v) else v) for k, v in rec.items()} for rec in records]
    r = client.post("/ml/predict", json={"model_id": model["id"], "records": records}, headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["predictions"]) == 3
    assert set(body["probabilities"][0]) == {"0", "1"}

    assert any(m["id"] == model["id"] for m in client.get("/ml/models", headers=auth).json())
    assert client.get(f"/ml/models/{model['id']}", headers=auth).status_code == 200
    assert client.get(f"/data/datasets/{ds['id']}", headers=auth).status_code == 200


def test_upload_rejects_large_file(client, auth):
    big = b"a,b\n" + b"1,2\n" * 400_000  # > MAX_UPLOAD_MB=1 nos testes
    r = client.post("/data/upload", files={"file": ("big.csv", big, "text/csv")}, headers=auth)
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "file_too_large"


def test_upload_rejects_garbage(client, auth):
    r = client.post("/data/upload", files={"file": ("x.csv", b"", "text/csv")}, headers=auth)
    assert r.status_code == 422


def test_upload_requires_key(client):
    r = client.post("/data/upload", files={"file": ("x.csv", b"a\n1\n", "text/csv")})
    assert r.status_code == 401


def test_predict_missing_columns(client, auth):
    df = make_classification_frame(120)
    ds = client.post(
        "/data/upload", files={"file": ("c.csv", _csv_bytes(df), "text/csv")}, headers=auth
    ).json()
    model = client.post(
        "/ml/train", json={"dataset_id": ds["id"], "target": "churn"}, headers=auth
    ).json()
    r = client.post(
        "/ml/predict", json={"model_id": model["id"], "records": [{"age": 3}]}, headers=auth
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "missing_features"


def test_unknown_model_404(client, auth):
    r = client.post("/ml/predict", json={"model_id": 99999, "records": [{"a": 1}]}, headers=auth)
    assert r.status_code == 404
