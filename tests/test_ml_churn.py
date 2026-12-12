"""Phase 8: churn model training, registry, scoring and access.

Unit tests use synthetic rows. Integration tests train on the
real enterprise.customers data, but track and register into a
temporary MLflow store, and write predictions only inside a
transaction that is rolled back, so the real registry and the
real churn_predictions table are not changed.
"""

import mlflow
import numpy as np
import pandas as pd
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from config.settings import settings
from database.agent_connection import agent_engine
from database.connection import engine
from ml.features import (
    FEATURES,
    ID_COLUMN,
    LABEL_COLUMN,
    data_fingerprint,
    load_customers,
    to_features,
)
from ml.model import (
    MODEL_KINDS,
    build_pipeline,
    promotion_decision,
    risk_level,
)
from ml.registry import champion_version, configure, load_champion
from ml.score_customers import score, score_and_write
from ml.train_churn import train


def synthetic_customers(n=200, seed=0):

    rng = np.random.default_rng(seed)
    contract = rng.choice(["Month-to-month", "One year", "Two year"], n)
    tenure = rng.integers(0, 72, n)

    churn = (
        (contract == "Month-to-month") & (tenure < 24)
    ) | (rng.random(n) < 0.05)

    return pd.DataFrame({
        "customer_id": [f"C{i:05d}" for i in range(n)],
        "gender": rng.choice(["Male", "Female"], n),
        "phone_service": rng.choice(["Yes", "No"], n),
        "internet_service": rng.choice(["DSL", "Fiber optic", "No"], n),
        "contract": contract,
        "payment_method": rng.choice(["Electronic check", "Mailed check"], n),
        "senior_citizen": rng.random(n) < 0.2,
        "partner": rng.random(n) < 0.5,
        "dependents": rng.random(n) < 0.3,
        "tenure": tenure,
        "monthly_charges": rng.uniform(20, 120, n).round(2),
        "total_charges": rng.uniform(20, 8000, n).round(2),
        "churn": churn,
    })


# ---------------------------------------------------------------
# Unit
# ---------------------------------------------------------------

def test_features_exclude_identifier_and_label():

    assert ID_COLUMN not in FEATURES
    assert LABEL_COLUMN not in FEATURES

    X = to_features(synthetic_customers(10))

    assert list(X.columns) == FEATURES


def test_to_features_rejects_missing_columns():

    df = synthetic_customers(5).drop(columns=["contract"])

    with pytest.raises(ValueError, match="contract"):
        to_features(df)


@pytest.mark.parametrize("probability,expected", [
    (0.0, "Low"),
    (0.2999, "Low"),
    (0.30, "Medium"),
    (0.5999, "Medium"),
    (0.60, "High"),
    (1.0, "High"),
])
def test_risk_level_boundaries(probability, expected):

    assert risk_level(probability, 0.60, 0.30) == expected


def test_risk_level_rejects_inverted_thresholds():

    with pytest.raises(ValueError):
        risk_level(0.5, 0.3, 0.6)


def test_promotion_gate():

    assert promotion_decision(0.79, None, 0.80)[0] is False
    assert promotion_decision(0.85, 0.86, 0.80)[0] is False
    assert promotion_decision(0.85, None, 0.80)[0] is True
    assert promotion_decision(0.85, 0.85, 0.80)[0] is True
    assert "below the minimum" in promotion_decision(0.5, None, 0.8)[1]


@pytest.mark.parametrize("kind", MODEL_KINDS)
def test_pipeline_handles_unseen_categories_and_missing_values(kind):

    df = synthetic_customers()
    pipeline = build_pipeline(kind).fit(to_features(df), df["churn"].astype(int))

    unusual = synthetic_customers(3, seed=1)
    unusual.loc[0, "contract"] = "Three year"
    unusual.loc[1, "total_charges"] = None

    probabilities = pipeline.predict_proba(to_features(unusual))[:, 1]

    assert probabilities.shape == (3,)
    assert ((probabilities >= 0) & (probabilities <= 1)).all()


def test_unknown_model_kind_rejected():

    with pytest.raises(ValueError):
        build_pipeline("random_guess")


def test_fingerprint_ignores_row_order_and_detects_label_change():

    df = synthetic_customers(30)
    shuffled = df.sample(frac=1, random_state=3)

    assert data_fingerprint(df) == data_fingerprint(shuffled)

    changed = df.copy()
    changed.loc[0, "churn"] = not changed.loc[0, "churn"]

    assert data_fingerprint(df) != data_fingerprint(changed)


def test_score_rows_match_thresholds():

    df = synthetic_customers()
    pipeline = build_pipeline("logistic_regression").fit(
        to_features(df), df["churn"].astype(int)
    )

    rows = score(pipeline, df)

    assert [r["customer_id"] for r in rows] == list(df["customer_id"])

    for row in rows:
        assert 0 <= row["churn_probability"] <= 1
        assert row["risk_level"] == risk_level(
            row["churn_probability"],
            settings.CHURN_HIGH_RISK_THRESHOLD,
            settings.CHURN_MEDIUM_RISK_THRESHOLD,
        )


# ---------------------------------------------------------------
# Integration: real data, temporary MLflow store
# ---------------------------------------------------------------

@pytest.fixture(scope="module")
def customers():

    with engine.connect() as connection:
        return load_customers(connection)


@pytest.fixture(scope="module")
def registry(tmp_path_factory, customers):

    store = tmp_path_factory.mktemp("mlflow")
    previous = mlflow.get_tracking_uri()

    client, _ = configure(
        uri=f"sqlite:///{store / 'mlflow.db'}",
        artifact_root=store / "artifacts",
    )

    first = train(customers, client=client)

    yield client, first

    mlflow.set_tracking_uri(previous)


@pytest.mark.integration
def test_training_registers_and_promotes(registry, customers):

    client, first = registry

    assert first["registered_version"] == 1
    assert first["promoted"] is True
    assert first["test_metrics"]["roc_auc"] >= settings.CHURN_MIN_ROC_AUC

    champion = champion_version(client)
    assert str(champion.version) == "1"

    run = client.get_run(first["run_id"])

    assert run.data.tags["data_sha256"] == data_fingerprint(customers)
    assert run.data.tags["data_rows"] == str(len(customers))
    assert run.data.params["model_kind"] == first["model_kind"]
    assert "test_roc_auc" in run.data.metrics
    assert "test_brier" in run.data.metrics

    for kind in MODEL_KINDS:
        assert f"cv_roc_auc_{kind}" in run.data.metrics


@pytest.mark.integration
def test_logged_model_signature_and_safe_format(registry):

    _, first = registry

    info = mlflow.models.get_model_info(first["model_uri"])
    inputs = info.signature.inputs.input_names()

    assert inputs == FEATURES
    assert info.flavors["sklearn"]["serialization_format"] == "skops"


@pytest.mark.integration
def test_failed_gate_registers_but_keeps_champion(registry, customers):

    client, _ = registry

    second = train(customers, client=client, min_auc=0.99)

    assert second["registered_version"] == 2
    assert second["promoted"] is False
    assert "below the minimum" in second["promotion_reason"]

    assert str(champion_version(client).version) == "1"

    tags = client.get_model_version(
        settings.CHURN_MODEL_NAME, "2"
    ).tags

    assert tags["promotion_gate"] == "failed"


@pytest.mark.integration
def test_load_champion_without_alias_fails(registry):

    client, _ = registry

    with pytest.raises(LookupError, match="train_churn"):
        load_champion(client, alias="does-not-exist")


@pytest.mark.integration
def test_scoring_writes_active_customers_once(registry):

    client, _ = registry

    with engine.connect() as connection:

        before = connection.execute(text(
            "SELECT COUNT(*) FROM enterprise.churn_predictions"
        )).scalar()

        connection.rollback()  # end the autobegun read

        transaction = connection.begin()

        try:
            first = score_and_write(connection, client)
            second = score_and_write(connection, client)

            active = connection.execute(text(
                "SELECT COUNT(*) FROM enterprise.customers "
                "WHERE churn = FALSE"
            )).scalar()

            stats = connection.execute(text(
                """
                SELECT
                    COUNT(*),
                    COUNT(DISTINCT customer_id),
                    COUNT(DISTINCT model_version),
                    MIN(churn_probability),
                    MAX(churn_probability),
                    COUNT(*) FILTER (WHERE c.churn)
                FROM enterprise.churn_predictions p
                JOIN enterprise.customers c USING (customer_id)
                """
            )).one()

        finally:
            transaction.rollback()

        after = connection.execute(text(
            "SELECT COUNT(*) FROM enterprise.churn_predictions"
        )).scalar()

    assert first["model_version"] == "churn_classifier:v1"
    assert first["scored"] == second["scored"] == active

    total, distinct, versions, low, high, churned = stats

    assert total == distinct == active
    assert versions == 1
    assert 0 <= low <= high <= 1
    assert churned == 0

    assert after == before


@pytest.mark.integration
def test_agent_reads_risk_view_but_cannot_change_predictions():

    with agent_engine.connect() as connection:

        connection.execute(text(
            "SELECT * FROM enterprise.v_churn_risk_summary LIMIT 1"
        )).all()

        for privilege in ("INSERT", "UPDATE", "DELETE"):
            assert connection.execute(text(
                "SELECT has_table_privilege(current_user, "
                "'enterprise.churn_predictions', :p)"
            ), {"p": privilege}).scalar() is False

    with agent_engine.connect() as connection:

        with pytest.raises(DBAPIError) as error:
            connection.execute(text(
                "DELETE FROM enterprise.churn_predictions WHERE FALSE"
            ))

        assert error.value.orig.sqlstate in ("25006", "42501")


@pytest.mark.integration
def test_sql_tool_path_allows_risk_view():

    from mcp_server.services import describe_table, execute_readonly_sql
    from mcp_server.errors import ToolError

    columns = {
        c["name"]
        for c in describe_table("enterprise.v_churn_risk_summary")["columns"]
    }

    assert {
        "model_version", "contract", "risk_level",
        "active_customers", "avg_churn_probability_pct",
    } <= columns

    result = execute_readonly_sql(
        "SELECT risk_level, SUM(active_customers) AS n "
        "FROM enterprise.v_churn_risk_summary GROUP BY risk_level"
    )

    assert result["row_count"] >= 0

    with pytest.raises(ToolError):
        execute_readonly_sql(
            "DELETE FROM enterprise.churn_predictions"
        )
