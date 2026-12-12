from time import perf_counter
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import text

from database.agent_connection import agent_engine

from tools.sql_validator import validate_sql


MAX_ROWS = 500

DEFAULT_STATEMENT_TIMEOUT_MS = 10000

MAX_STATEMENT_TIMEOUT_MS = 30000


def serialise(value):

    if isinstance(value, Decimal):
        return str(value)

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    return value


def execute_sql(
    query: str,
    max_rows: int = MAX_ROWS,
    statement_timeout_ms: int = DEFAULT_STATEMENT_TIMEOUT_MS
):

    # Both values are interpolated into SQL below, so
    # accept only bounded integers.
    if (
        isinstance(max_rows, bool)
        or not isinstance(max_rows, int)
        or not 1 <= max_rows <= MAX_ROWS
    ):
        raise ValueError(
            f"max_rows must be between 1 and {MAX_ROWS}"
        )

    if (
        isinstance(statement_timeout_ms, bool)
        or not isinstance(statement_timeout_ms, int)
        or not 1 <= statement_timeout_ms
        <= MAX_STATEMENT_TIMEOUT_MS
    ):
        raise ValueError(
            "statement_timeout_ms must be between 1 and "
            f"{MAX_STATEMENT_TIMEOUT_MS}"
        )

    safe_query = validate_sql(query)

    start = perf_counter()

    # Fetch one additional row to detect truncation.
    bounded_query = f"""
        SELECT *
        FROM ({safe_query}) AS agent_result
        LIMIT {max_rows + 1}
    """

    with agent_engine.begin() as connection:

        connection.execute(
            text("SET TRANSACTION READ ONLY")
        )

        connection.execute(
            text(
                "SET LOCAL statement_timeout = "
                f"{statement_timeout_ms}"
            )
        )

        result = connection.execute(
            text(bounded_query)
        )

        columns = list(result.keys())

        rows = result.mappings().all()

    truncated = len(rows) > max_rows

    records = [

        {
            key: serialise(value)
            for key, value in row.items()
        }

        for row in rows[:max_rows]

    ]

    return {

        "sql": safe_query,

        "columns": columns,

        "records": records,

        "row_count": len(records),

        "truncated": truncated,

        "execution_seconds": round(
            perf_counter() - start,
            4
        )

    }


if __name__ == "__main__":

    result = execute_sql(
        """
        SELECT *
        FROM enterprise.v_churn_summary
        ORDER BY churn_rate DESC
        """
    )

    print(result)