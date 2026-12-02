"""Synthetic, imbalanced tabular datasets for tests and smoke checks (no real data)."""

import numpy as np
import pandas as pd


def make_classification_frame(n: int = 400, seed: int = 0) -> pd.DataFrame:
    """Binary target `churn` with ~15% positives, numeric + categorical features and
    some missing values."""
    rng = np.random.default_rng(seed)
    age = rng.integers(18, 80, n).astype(float)
    income = rng.normal(5000, 1500, n).round(2)
    plan = rng.choice(["basic", "plus", "pro"], n, p=[0.6, 0.3, 0.1])
    region = rng.choice(["north", "south", "east", "west"], n)
    logit = -2.6 + 0.04 * (age - 50) - 0.0006 * (income - 5000) + np.where(plan == "basic", 1.2, 0)
    churn = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(int)
    df = pd.DataFrame(
        {"age": age, "income": income, "plan": plan, "region": region, "churn": churn}
    )
    df.loc[rng.choice(n, n // 20, replace=False), "income"] = np.nan
    df.loc[rng.choice(n, n // 25, replace=False), "region"] = None
    return df


def make_regression_frame(n: int = 300, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    x1 = rng.normal(0, 1, n)
    x2 = rng.normal(0, 1, n)
    cat = rng.choice(["a", "b"], n)
    y = 3 * x1 - 2 * x2 + np.where(cat == "a", 5, 0) + rng.normal(0, 0.5, n)
    return pd.DataFrame({"x1": x1, "x2": x2, "cat": cat, "price": y.round(3)})


if __name__ == "__main__":
    # `uv run python -m tests.synthetic > scripts/sample_data.csv`
    print(make_classification_frame().to_csv(index=False), end="")
