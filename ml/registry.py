"""Local MLflow tracking and model registry helpers."""

from pathlib import Path

import ml  # noqa: F401  (disables MLflow telemetry first)

import mlflow
from mlflow.exceptions import MlflowException
from mlflow.tracking import MlflowClient

from config.settings import settings


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STORE = PROJECT_ROOT / "mlruns"
EXPERIMENT_NAME = "churn-prediction"


def tracking_uri() -> str:

    if settings.MLFLOW_TRACKING_URI:
        return settings.MLFLOW_TRACKING_URI

    DEFAULT_STORE.mkdir(exist_ok=True)

    return f"sqlite:///{DEFAULT_STORE / 'mlflow.db'}"


def configure(
    uri: str | None = None,
    artifact_root: Path | None = None,
    experiment: str = EXPERIMENT_NAME,
):
    """Point MLflow at the store and return (client, experiment_id)."""

    uri = uri or tracking_uri()

    mlflow.set_tracking_uri(uri)
    mlflow.set_registry_uri(uri)

    if artifact_root is None:
        artifact_root = DEFAULT_STORE / "artifacts"

    client = MlflowClient(tracking_uri=uri, registry_uri=uri)

    name = experiment
    experiment = client.get_experiment_by_name(name)

    if experiment is None:
        artifact_root.mkdir(parents=True, exist_ok=True)
        experiment_id = client.create_experiment(
            name,
            artifact_location=artifact_root.resolve().as_uri(),
        )
    else:
        experiment_id = experiment.experiment_id

    mlflow.set_experiment(experiment_id=experiment_id)

    return client, experiment_id


def champion_version(client, name: str | None = None, alias: str | None = None):
    """The ModelVersion behind the alias, or None."""

    name = name or settings.CHURN_MODEL_NAME
    alias = alias or settings.CHURN_MODEL_ALIAS

    try:
        return client.get_model_version_by_alias(name, alias)
    except MlflowException:
        return None


def run_metric(client, run_id: str, key: str):

    return client.get_run(run_id).data.metrics.get(key)


def load_champion(client, name: str | None = None, alias: str | None = None):
    """Return (model, ModelVersion) for the alias; raise if none."""

    name = name or settings.CHURN_MODEL_NAME
    alias = alias or settings.CHURN_MODEL_ALIAS

    version = champion_version(client, name, alias)

    if version is None:
        raise LookupError(
            f"No '{alias}' version of model '{name}'. "
            "Run: python -m ml.train_churn"
        )

    model = mlflow.sklearn.load_model(
        f"models:/{name}/{version.version}"
    )

    return model, version


def model_version_label(name: str, version) -> str:

    return f"{name}:v{version}"
