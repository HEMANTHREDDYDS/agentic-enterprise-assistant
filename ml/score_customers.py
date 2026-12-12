"""Score active customers with the champion model.

    python -m ml.score_customers

Replaces the contents of enterprise.churn_predictions in
one transaction with scores from the current champion
version, so the table always reflects exactly one model
version. Customers who have already churned are not
scored. Run history stays in MLflow.
"""

from datetime import datetime, timezone

import ml  # noqa: F401

from sqlalchemy import text

from config.settings import settings
from database.connection import engine
from ml.features import load_customers, to_features
from ml.model import risk_level
from ml.registry import configure, load_champion, model_version_label


def score(model, df) -> list[dict]:

    probabilities = model.predict_proba(to_features(df))[:, 1]

    high = settings.CHURN_HIGH_RISK_THRESHOLD
    medium = settings.CHURN_MEDIUM_RISK_THRESHOLD

    return [
        {
            "customer_id": customer_id,
            "churn_probability": round(float(p), 5),
            "risk_level": risk_level(float(p), high, medium),
        }
        for customer_id, p in zip(df["customer_id"], probabilities)
    ]


def write_predictions(connection, rows: list[dict], model_version: str) -> int:
    """Replace all predictions. Caller owns the transaction."""

    scored_at = datetime.now(timezone.utc).replace(tzinfo=None)

    connection.execute(text("DELETE FROM enterprise.churn_predictions"))

    if rows:
        connection.execute(
            text(
                """
                INSERT INTO enterprise.churn_predictions
                    (customer_id, churn_probability, risk_level,
                     model_version, prediction_date)
                VALUES
                    (:customer_id, :churn_probability, :risk_level,
                     :model_version, :prediction_date)
                """
            ),
            [
                {
                    **row,
                    "model_version": model_version,
                    "prediction_date": scored_at,
                }
                for row in rows
            ],
        )

    return len(rows)


def score_and_write(connection, client) -> dict:

    model, version = load_champion(client)
    label = model_version_label(settings.CHURN_MODEL_NAME, version.version)

    df = load_customers(connection, active_only=True)
    rows = score(model, df)
    count = write_predictions(connection, rows, label)

    levels = {}
    for row in rows:
        levels[row["risk_level"]] = levels.get(row["risk_level"], 0) + 1

    return {"model_version": label, "scored": count, "risk_levels": levels}


def main():

    client, _ = configure()

    with engine.begin() as connection:
        result = score_and_write(connection, client)

    print(f"Model: {result['model_version']}")
    print(f"Active customers scored: {result['scored']}")
    for level in ("High", "Medium", "Low"):
        print(f"  {level}: {result['risk_levels'].get(level, 0)}")


if __name__ == "__main__":
    main()
