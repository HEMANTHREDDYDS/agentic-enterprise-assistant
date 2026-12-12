"""Model pipelines, metrics, risk bands and the promotion gate."""

from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from ml.features import (
    BOOLEAN_FEATURES,
    CATEGORICAL_FEATURES,
    NUMERIC_FEATURES,
)


MODEL_KINDS = ("logistic_regression", "gradient_boosting")

RISK_LEVELS = ("High", "Medium", "Low")


def build_pipeline(kind: str, seed: int = 42) -> Pipeline:
    """No class re-weighting: the scores are stored as churn
    probabilities, so they must stay calibrated."""

    preprocess = ColumnTransformer([
        (
            "categorical",
            Pipeline([
                ("impute", SimpleImputer(
                    strategy="constant", fill_value="Unknown"
                )),
                ("encode", OneHotEncoder(
                    handle_unknown="ignore",
                    sparse_output=False,
                )),
            ]),
            CATEGORICAL_FEATURES,
        ),
        (
            "boolean",
            SimpleImputer(strategy="most_frequent"),
            BOOLEAN_FEATURES,
        ),
        (
            "numeric",
            Pipeline([
                ("impute", SimpleImputer(strategy="median")),
                ("scale", StandardScaler()),
            ]),
            NUMERIC_FEATURES,
        ),
    ])

    if kind == "logistic_regression":
        estimator = LogisticRegression(
            max_iter=2000,
            random_state=seed,
        )
    elif kind == "gradient_boosting":
        estimator = HistGradientBoostingClassifier(
            max_iter=200,
            learning_rate=0.05,
            max_leaf_nodes=15,
            random_state=seed,
        )
    else:
        raise ValueError(f"Unknown model kind: {kind}")

    return Pipeline([
        ("preprocess", preprocess),
        ("model", estimator),
    ])


def evaluate(y_true, probabilities, threshold: float = 0.5) -> dict:

    predicted = (probabilities >= threshold).astype(int)

    return {
        "roc_auc": float(roc_auc_score(y_true, probabilities)),
        "pr_auc": float(
            average_precision_score(y_true, probabilities)
        ),
        "brier": float(brier_score_loss(y_true, probabilities)),
        "f1": float(f1_score(y_true, predicted)),
        "precision": float(
            precision_score(y_true, predicted, zero_division=0)
        ),
        "recall": float(recall_score(y_true, predicted)),
    }


def risk_level(probability: float, high: float, medium: float) -> str:

    if not 0.0 <= medium <= high <= 1.0:
        raise ValueError("Risk thresholds must satisfy 0 <= medium <= high <= 1")

    if probability >= high:
        return "High"

    if probability >= medium:
        return "Medium"

    return "Low"


def promotion_decision(
    candidate_auc: float,
    champion_auc,
    min_auc: float,
):
    """Return (promote, reason)."""

    if candidate_auc < min_auc:
        return (
            False,
            f"held-out ROC AUC {candidate_auc:.4f} is below "
            f"the minimum {min_auc:.2f}",
        )

    if champion_auc is not None and candidate_auc < champion_auc:
        return (
            False,
            f"held-out ROC AUC {candidate_auc:.4f} is below "
            f"the current champion's {champion_auc:.4f}",
        )

    return True, "passed the promotion gate"
