"""Phase 8: churn model training, registry and scoring.

MLflow runs locally. Its anonymous usage telemetry is
switched off before mlflow is imported anywhere in this
package, so no project data or metadata leaves the machine.
"""

import os

os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
os.environ.setdefault("DO_NOT_TRACK", "1")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
