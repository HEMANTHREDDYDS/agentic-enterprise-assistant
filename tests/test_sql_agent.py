import pytest

from tools.sql_validator import validate_sql
from tools.sql_executor import execute_sql


def test_valid_query():

    query = """
        SELECT COUNT(*)
        FROM enterprise.customers
    """

    assert validate_sql(query)


@pytest.mark.parametrize("query", [

    "DELETE FROM enterprise.customers",

    "DROP TABLE enterprise.customers",

    "UPDATE enterprise.customers SET tenure = 0",

    "SELECT * FROM pg_catalog.pg_roles",

    "SELECT * FROM enterprise.documents",

    "SELECT pg_sleep(20) FROM enterprise.customers",

    """
    SELECT * FROM enterprise.customers;
    DELETE FROM enterprise.customers
    """

])
def test_unsafe_queries(query):

    with pytest.raises(ValueError):
        validate_sql(query)


def test_query_execution():

    result = execute_sql(
        """
        SELECT COUNT(*) AS total
        FROM enterprise.customers
        """
    )

    assert result["records"][0]["total"] > 0


def test_row_limit():

    result = execute_sql(
        """
        SELECT customer_id
        FROM enterprise.customers
        """
    )

    assert result["row_count"] <= 500
    assert result["truncated"] is True