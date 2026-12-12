"""Train, evaluate, track and register the churn model.

    python -m ml.train_churn [--seed 42] [--test-size 0.2] [--no-register]

Two candidates are compared by 5-fold cross-validated ROC
AUC on the training split. The winner is refit on the
training split, scored once on the held-out test split,
logged to MLflow and registered. The 'champion' alias moves
to it only if it passes the promotion gate.
"""

import argparse
import subprocess

import ml  # noqa: F401

import mlflow
import mlflow.sklearn
from mlflow.models import infer_signature
from sklearn.model_selection import (
    StratifiedKFold,
    cross_val_score,
    train_test_split,
)

from config.settings import settings
from database.connection import engine
from ml.features import (
    FEATURES,
    data_fingerprint,
    load_customers,
    to_features,
    to_label,
)
from ml.model import (
    MODEL_KINDS,
    build_pipeline,
    evaluate,
    promotion_decision,
)
from ml.registry import champion_version, configure, run_metric


def _git_commit() -> str:

    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
    except Exception:
        return "unknown"


def train(
    df,
    seed: int = 42,
    test_size: float = 0.2,
    register: bool = True,
    min_auc: float | None = None,
    model_name: str | None = None,
    alias: str | None = None,
    client=None,
) -> dict:

    model_name = model_name or settings.CHURN_MODEL_NAME
    alias = alias or settings.CHURN_MODEL_ALIAS
    min_auc = settings.CHURN_MIN_ROC_AUC if min_auc is None else min_auc

    if client is None:
        client, _ = configure()

    X = to_features(df)
    y = to_label(df)

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=test_size, stratify=y, random_state=seed
    )

    folds = StratifiedKFold(n_splits=5, shuffle=True, random_state=seed)

    cv_scores = {
        kind: float(cross_val_score(
            build_pipeline(kind, seed), X_train, y_train,
            cv=folds, scoring="roc_auc",
        ).mean())
        for kind in MODEL_KINDS
    }

    best_kind = max(cv_scores, key=cv_scores.get)

    pipeline = build_pipeline(best_kind, seed)
    pipeline.fit(X_train, y_train)

    probabilities = pipeline.predict_proba(X_test)[:, 1]
    metrics = evaluate(y_test, probabilities)

    with mlflow.start_run(run_name=f"churn-{best_kind}") as run:

        mlflow.log_params({
            "model_kind": best_kind,
            "seed": seed,
            "test_size": test_size,
            "cv_folds": 5,
            "features": ",".join(FEATURES),
            "train_rows": len(X_train),
            "test_rows": len(X_test),
        })

        mlflow.log_metrics({
            f"cv_roc_auc_{kind}": score
            for kind, score in cv_scores.items()
        })
        mlflow.log_metrics({f"test_{k}": v for k, v in metrics.items()})

        mlflow.set_tags({
            "data_sha256": data_fingerprint(df),
            "data_rows": str(len(df)),
            "data_source": "enterprise.customers",
            "git_commit": _git_commit(),
        })

        signature = infer_signature(
            X_test, pipeline.predict_proba(X_test)[:, 1]
        )

        model_info = mlflow.sklearn.log_model(
            pipeline,
            name="model",
            signature=signature,
            # skops (not pickle) format. numpy.dtype is the
            # encoder's dtype setting; it carries no code.
            skops_trusted_types=["numpy.dtype"],
            registered_model_name=model_name if register else None,
        )

        run_id = run.info.run_id

    result = {
        "run_id": run_id,
        "model_kind": best_kind,
        "cv_roc_auc": cv_scores,
        "test_metrics": metrics,
        "registered_version": None,
        "promoted": False,
        "promotion_reason": "registration skipped",
        "model_uri": model_info.model_uri,
    }

    if not register:
        return result

    version = model_info.registered_model_version
    result["registered_version"] = int(version)

    current = champion_version(client, model_name, alias)
    champion_auc = (
        run_metric(client, current.run_id, "test_roc_auc")
        if current is not None else None
    )

    promote, reason = promotion_decision(
        metrics["roc_auc"], champion_auc, min_auc
    )

    client.set_model_version_tag(
        model_name, version, "promotion_gate",
        "passed" if promote else "failed",
    )

    if promote:
        client.set_registered_model_alias(model_name, alias, version)

    result["promoted"] = promote
    result["promotion_reason"] = reason

    return result


def main():

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--test-size", type=float, default=0.2)
    parser.add_argument("--no-register", action="store_true")
    args = parser.parse_args()

    with engine.connect() as connection:
        df = load_customers(connection)

    result = train(
        df,
        seed=args.seed,
        test_size=args.test_size,
        register=not args.no_register,
    )

    print(f"Rows: {len(df)}")
    print("Cross-validated ROC AUC (training split):")
    for kind, score in result["cv_roc_auc"].items():
        print(f"  {kind}: {score:.4f}")
    print(f"Selected: {result['model_kind']}")
    print("Held-out test metrics:")
    for key, value in result["test_metrics"].items():
        print(f"  {key}: {value:.4f}")
    print(f"MLflow run: {result['run_id']}")

    if result["registered_version"] is not None:
        print(
            f"Registered {settings.CHURN_MODEL_NAME} "
            f"version {result['registered_version']}"
        )
        status = "promoted to" if result["promoted"] else "NOT promoted to"
        print(
            f"{status} '{settings.CHURN_MODEL_ALIAS}': "
            f"{result['promotion_reason']}"
        )


if __name__ == "__main__":
    main()
