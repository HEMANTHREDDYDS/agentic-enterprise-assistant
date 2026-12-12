"""Feature definitions for the churn model.

The model sees only customer attributes. The label
(churn) and the identifier (customer_id) are never
features.
"""

import hashlib

import pandas as pd
from sqlalchemy import text


ID_COLUMN = "customer_id"
LABEL_COLUMN = "churn"

CATEGORICAL_FEATURES = [
    "gender",
    "phone_service",
    "internet_service",
    "contract",
    "payment_method",
]

BOOLEAN_FEATURES = [
    "senior_citizen",
    "partner",
    "dependents",
]

NUMERIC_FEATURES = [
    "tenure",
    "monthly_charges",
    "total_charges",
]

FEATURES = (
    CATEGORICAL_FEATURES
    + BOOLEAN_FEATURES
    + NUMERIC_FEATURES
)


def load_customers(connection, active_only=False) -> pd.DataFrame:

    query = (
        "SELECT customer_id, "
        + ", ".join(FEATURES)
        + ", churn FROM enterprise.customers"
    )

    if active_only:
        query += " WHERE churn = FALSE"

    query += " ORDER BY customer_id"

    return pd.read_sql(text(query), connection)


def to_features(df: pd.DataFrame) -> pd.DataFrame:

    missing = [c for c in FEATURES if c not in df.columns]

    if missing:
        raise ValueError(f"Missing feature columns: {missing}")

    X = df[FEATURES].copy()

    for column in CATEGORICAL_FEATURES:
        X[column] = X[column].astype("object")

    for column in BOOLEAN_FEATURES:
        X[column] = X[column].astype("float64")

    for column in NUMERIC_FEATURES:
        X[column] = pd.to_numeric(
            X[column], errors="coerce"
        ).astype("float64")

    return X


def to_label(df: pd.DataFrame) -> pd.Series:

    return df[LABEL_COLUMN].astype(int)


def data_fingerprint(df: pd.DataFrame) -> str:
    """SHA-256 of the training rows, for run lineage."""

    canonical = (
        df[[ID_COLUMN] + FEATURES + [LABEL_COLUMN]]
        .sort_values(ID_COLUMN)
        .to_csv(index=False)
    )

    return hashlib.sha256(
        canonical.encode("utf-8")
    ).hexdigest()
