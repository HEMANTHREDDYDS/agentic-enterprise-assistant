from time import perf_counter
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import text

from database.agent_connection import agent_engine

from tools.sql_validator import validate_sql


MAX_ROWS = 500


def serialise(value):

    if isinstance(value, Decimal):
        return str(value)

    if isinstance(value, (date, datetime)):
        return value.isoformat()

    return value


def execute_sql(query: str):

    safe_query = validate_sql(query)

    start = perf_counter()

    # Fetch one additional row to detect truncation.
    bounded_query = f"""
        SELECT *
        FROM ({safe_query}) AS agent_result
        LIMIT {MAX_ROWS + 1}
    """

    with agent_engine.begin() as connection:

        connection.execute(
            text("SET TRANSACTION READ ONLY")
        )

        connection.execute(
            text("SET LOCAL statement_timeout = '10s'")
        )

        result = connection.execute(
            text(bounded_query)
        )

        columns = list(result.keys())

        rows = result.mappings().all()

    truncated = len(rows) > MAX_ROWS

    records = [

        {
            key: serialise(value)
            for key, value in row.items()
        }

        for row in rows[:MAX_ROWS]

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