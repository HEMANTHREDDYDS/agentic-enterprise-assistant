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


@pytest.mark.parametrize("query", [

    """
    SELECT contract, COUNT(*) FROM enterprise.customers
    WHERE churn = FALSE AND tenure > 12 OR contract = 'Two year'
    GROUP BY contract
    """,

    """
    SELECT CASE WHEN tenure < 12 THEN 'new' ELSE 'established' END
    FROM enterprise.customers
    """,

    """
    SELECT contract, SUM(active_customers)
    FROM enterprise.v_churn_risk_summary
    WHERE risk_level = 'High' AND model_version = 'churn_classifier:v1'
    GROUP BY contract
    """

])
def test_boolean_and_case_syntax_allowed(query):

    # sqlglot models AND/OR and CASE as functions; they
    # are syntax and must not be rejected as such.
    assert validate_sql(query)


@pytest.mark.parametrize("query", [

    """
    SELECT COUNT(*) FROM enterprise.customers
    WHERE churn = FALSE AND pg_sleep(5) IS NOT NULL
    """,

    """
    SELECT CASE WHEN tenure > 0 THEN pg_read_file('/etc/passwd')
    END FROM enterprise.customers
    """,

    """
    SELECT COUNT(*) FROM enterprise.customers
    WHERE tenure > 0 OR current_setting('is_superuser') = 'on'
    """

])
def test_unsafe_functions_inside_boolean_and_case_rejected(query):

    with pytest.raises(ValueError, match="Function not allowed"):
        validate_sql(query)


@pytest.mark.integration
def test_query_execution():

    result = execute_sql(
        """
        SELECT COUNT(*) AS total
        FROM enterprise.customers
        """
    )

    assert result["records"][0]["total"] > 0


@pytest.mark.integration
def test_row_limit():

    result = execute_sql(
        """
        SELECT customer_id
        FROM enterprise.customers
        """
    )

    assert result["row_count"] <= 500
    assert result["truncated"] is True