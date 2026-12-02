"""Classic tabular ML: profile a DataFrame, detect the task, train and compare models.

Everything is plain scikit-learn. One `Pipeline` (preprocessing + estimator) is the unit
that gets saved, so prediction applies exactly the same preprocessing as training.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier, DummyRegressor
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    r2_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

from app.errors import AppError

logger = logging.getLogger(__name__)

RANDOM_STATE = 42
TEST_SIZE = 0.2
MAX_CLASSES_FOR_INT_TARGET = 20
MIN_ROWS = 20
IMPORTANCE_SAMPLE = 2000


@dataclass
class TrainResult:
    task: str
    best_name: str
    pipeline: Pipeline
    results: dict[str, dict[str, Any]]
    feature_columns: dict[str, str]
    feature_importance: list[dict[str, float]] = field(default_factory=list)
    classes: list[Any] | None = None

    @property
    def metrics(self) -> dict[str, Any]:
        """Everything stored in `ml_models.metrics`."""
        return {
            "best_model": self.best_name,
            "test_size": TEST_SIZE,
            "random_state": RANDOM_STATE,
            "models": self.results,
            "feature_importance": self.feature_importance,
            "classes": self.classes,
        }


# ---------- profiling ----------


def profile_dataframe(df: pd.DataFrame) -> dict[str, Any]:
    return {
        "n_rows": len(df),
        "n_columns": df.shape[1],
        "columns": [
            {
                "name": str(col),
                "dtype": str(df[col].dtype),
                "n_missing": int(df[col].isna().sum()),
                "n_unique": int(df[col].nunique(dropna=True)),
            }
            for col in df.columns
        ],
    }


def detect_task(y: pd.Series) -> str:
    """Numbers with many distinct values -> regression; anything else -> classification."""
    if pd.api.types.is_bool_dtype(y) or not pd.api.types.is_numeric_dtype(y):
        return "classification"
    if pd.api.types.is_integer_dtype(y) and y.nunique() <= MAX_CLASSES_FOR_INT_TARGET:
        return "classification"
    if pd.api.types.is_float_dtype(y) and y.nunique() <= 2:
        return "classification"
    return "regression"


# ---------- pipeline building ----------


def _to_object(X: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """Cast categorical columns to plain `object` (with NaN for missing values) so the
    imputer and one-hot encoder behave the same for str/bool/pandas string dtypes.
    Module-level function so the fitted pipeline can be pickled."""
    X = X.copy()
    for col in columns:
        X[col] = X[col].astype(object).where(X[col].notna(), np.nan)
    return X


def build_preprocessor(X: pd.DataFrame) -> tuple[Pipeline, list[str], list[str]]:
    numeric = [c for c in X.columns if pd.api.types.is_numeric_dtype(X[c])]
    numeric = [c for c in numeric if not pd.api.types.is_bool_dtype(X[c])]
    categorical = [c for c in X.columns if c not in numeric]

    columns = ColumnTransformer(
        [
            (
                "num",
                Pipeline(
                    [("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]
                ),
                numeric,
            ),
            (
                "cat",
                Pipeline(
                    [
                        ("impute", SimpleImputer(strategy="most_frequent")),
                        (
                            "onehot",
                            OneHotEncoder(
                                handle_unknown="infrequent_if_exist",
                                max_categories=20,
                                sparse_output=False,  # HistGradientBoosting exige matriz densa
                            ),
                        ),
                    ]
                ),
                categorical,
            ),
        ]
    )
    pre = Pipeline(
        [
            ("cast", FunctionTransformer(_to_object, kw_args={"columns": categorical})),
            ("columns", columns),
        ]
    )
    return pre, numeric, categorical


def candidate_models(task: str) -> dict[str, Any]:
    """Baseline + linear + two tree ensembles. `class_weight="balanced"` where supported."""
    if task == "classification":
        return {
            "baseline": DummyClassifier(strategy="most_frequent"),
            "logistic_regression": LogisticRegression(max_iter=2000, class_weight="balanced"),
            "random_forest": RandomForestClassifier(
                n_estimators=200, class_weight="balanced", random_state=RANDOM_STATE, n_jobs=-1
            ),
            "hist_gradient_boosting": HistGradientBoostingClassifier(
                class_weight="balanced", random_state=RANDOM_STATE
            ),
        }
    return {
        "baseline": DummyRegressor(strategy="mean"),
        "ridge": Ridge(),
        "random_forest": RandomForestRegressor(
            n_estimators=200, random_state=RANDOM_STATE, n_jobs=-1
        ),
        "hist_gradient_boosting": HistGradientBoostingRegressor(random_state=RANDOM_STATE),
    }


# ---------- metrics ----------


def classification_metrics(pipe: Pipeline, X_test, y_test, classes: list) -> dict[str, Any]:
    pred = pipe.predict(X_test)
    metrics: dict[str, Any] = {
        "accuracy": float(accuracy_score(y_test, pred)),
        "f1_macro": float(f1_score(y_test, pred, average="macro", zero_division=0)),
        "confusion_matrix": {
            "labels": [_py(c) for c in classes],
            "matrix": confusion_matrix(y_test, pred, labels=classes).tolist(),
        },
    }
    if len(classes) == 2 and hasattr(pipe, "predict_proba"):
        positive = pipe.classes_[1]
        scores = pipe.predict_proba(X_test)[:, 1]
        y_bin = (np.asarray(y_test) == positive).astype(int)
        if 0 < y_bin.sum() < len(y_bin):
            metrics["roc_auc"] = float(roc_auc_score(y_bin, scores))
            metrics["pr_auc"] = float(average_precision_score(y_bin, scores))
            metrics["positive_class"] = _py(positive)
    return metrics


def regression_metrics(pipe: Pipeline, X_test, y_test) -> dict[str, float]:
    pred = pipe.predict(X_test)
    return {
        "mae": float(mean_absolute_error(y_test, pred)),
        "rmse": float(np.sqrt(mean_squared_error(y_test, pred))),
        "r2": float(r2_score(y_test, pred)),
    }


def _py(value: Any) -> Any:
    """numpy scalar -> plain Python (for JSON)."""
    return value.item() if hasattr(value, "item") else value


# ---------- training ----------


def train_and_compare(df: pd.DataFrame, target: str) -> TrainResult:
    if target not in df.columns:
        raise AppError("unknown_target", f"Column '{target}' not found in dataset.", 422)
    df = df[df[target].notna()]
    if len(df) < MIN_ROWS:
        raise AppError("too_few_rows", f"Need at least {MIN_ROWS} rows with a target.", 422)

    y = df[target]
    X = df.drop(columns=[target])
    X = X.loc[:, X.notna().any()]  # remove colunas totalmente vazias
    if X.shape[1] == 0:
        raise AppError("no_features", "The dataset has no usable feature columns.", 422)
    if y.nunique() < 2:
        raise AppError("constant_target", "The target has a single value.", 422)

    task = detect_task(y)
    classes = sorted(y.unique().tolist(), key=str) if task == "classification" else None
    stratify = None
    if task == "classification" and y.value_counts().min() >= 2:
        stratify = y  # mantém a proporção das classes no treino e no teste
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=TEST_SIZE, random_state=RANDOM_STATE, stratify=stratify
    )

    pre, _, _ = build_preprocessor(X)
    results: dict[str, dict[str, Any]] = {}
    fitted: dict[str, Pipeline] = {}
    for name, estimator in candidate_models(task).items():
        pipe = Pipeline([("pre", clone(pre)), ("model", estimator)])
        try:
            pipe.fit(X_train, y_train)
        except Exception as exc:  # um modelo com erro não aborta a comparação
            logger.warning("Model %s failed: %s", name, exc)
            results[name] = {"error": str(exc)[:300]}
            continue
        fitted[name] = pipe
        if task == "classification":
            results[name] = classification_metrics(pipe, X_test, y_test, classes)
        else:
            results[name] = regression_metrics(pipe, X_test, y_test)

    if not fitted:
        raise AppError("training_failed", "No model could be trained on this dataset.", 422)
    if task == "classification":
        best_name = max(fitted, key=lambda n: results[n]["f1_macro"])
        scoring = "f1_macro"
    else:
        best_name = min(fitted, key=lambda n: results[n]["rmse"])
        scoring = "neg_root_mean_squared_error"

    importance = _feature_importance(fitted[best_name], X_test, y_test, scoring)

    # Artefato final: mesmo pipeline re-treinado com todas as linhas (as métricas de teste
    # acima continuam honestas, pois vieram do hold-out).
    final = Pipeline([("pre", clone(pre)), ("model", clone(candidate_models(task)[best_name]))])
    final.fit(X, y)

    return TrainResult(
        task=task,
        best_name=best_name,
        pipeline=final,
        results=results,
        feature_columns={str(c): str(X[c].dtype) for c in X.columns},
        feature_importance=importance,
        classes=[_py(c) for c in classes] if classes else None,
    )


def _feature_importance(pipe: Pipeline, X_test, y_test, scoring: str) -> list[dict[str, float]]:
    """Permutation importance on the held-out set, per *original* column (works for any
    model, unlike `feature_importances_`)."""
    if isinstance(pipe.named_steps["model"], DummyClassifier | DummyRegressor):
        return []
    if len(X_test) > IMPORTANCE_SAMPLE:
        X_test = X_test.sample(IMPORTANCE_SAMPLE, random_state=RANDOM_STATE)
        y_test = y_test.loc[X_test.index]
    result = permutation_importance(
        pipe, X_test, y_test, scoring=scoring, n_repeats=5, random_state=RANDOM_STATE
    )
    ranked = sorted(zip(X_test.columns, result.importances_mean, strict=True), key=lambda t: -t[1])
    return [{"feature": str(f), "importance": round(float(v), 6)} for f, v in ranked[:20]]


def predict(pipe: Pipeline, task: str, X: pd.DataFrame) -> tuple[list, list[dict] | None]:
    preds = [_py(p) for p in pipe.predict(X)]
    probas = None
    if task == "classification" and hasattr(pipe, "predict_proba"):
        labels = [str(_py(c)) for c in pipe.classes_]
        probas = [
            {label: round(float(p), 6) for label, p in zip(labels, row, strict=True)}
            for row in pipe.predict_proba(X)
        ]
    return preds, probas
