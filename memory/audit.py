"""Append-only audit trail.

Records identifiers, decisions and outcomes only: never
report text, questions, prompts, SQL or secrets. Details are
limited to short scalar values.
"""

import json

from sqlalchemy import text
from sqlalchemy.engine import Engine


MAX_DETAIL_LENGTH = 200


def _safe_details(details: dict) -> dict:

    safe = {}

    for key, value in details.items():

        if value is None or isinstance(value, (bool, int, float)):
            safe[key] = value

        else:
            safe[key] = str(value)[:MAX_DETAIL_LENGTH]

    return safe


def write_audit(
    engine: Engine,
    event_type: str,
    outcome: str,
    user_id: str | None = None,
    thread_id: str | None = None,
    request_id: str | None = None,
    **details
):

    with engine.begin() as connection:

        connection.execute(

            text(
                """
                INSERT INTO memory.audit_logs
                    (event_type, outcome, user_id,
                     thread_id, request_id, details)
                VALUES
                    (:event_type, :outcome, :user_id,
                     CAST(:thread_id AS UUID),
                     CAST(:request_id AS UUID),
                     CAST(:details AS JSONB))
                """
            ),

            {
                "event_type": event_type,
                "outcome": outcome,
                "user_id": user_id,
                "thread_id": thread_id,
                "request_id": request_id,
                "details": json.dumps(_safe_details(details))
            }

        )


def read_audit(engine: Engine, thread_id: str) -> list[dict]:

    with engine.connect() as connection:

        return [

            dict(row)

            for row in connection.execute(
                text(
                    """
                    SELECT event_type, outcome, user_id,
                           request_id::text AS request_id,
                           details, event_time
                    FROM memory.audit_logs
                    WHERE thread_id = CAST(:thread_id AS UUID)
                    ORDER BY audit_id
                    """
                ),
                {"thread_id": thread_id}
            ).mappings()

        ]
