import sqlglot

from sqlglot import exp

from database.schema_context import ALLOWED_TABLES


BLOCKED_EXPRESSIONS = {

    "Insert", "Update", "Delete",
    "Drop", "Create", "Alter",
    "TruncateTable", "Command",
    "Copy", "Merge", "Grant",
    "Revoke", "Transaction",
    "Commit", "Rollback",
    "Into", "Lock"

}


ALLOWED_FUNCTIONS = {

    "COUNT", "SUM", "AVG", "MIN", "MAX",
    "ROUND", "COALESCE", "NULLIF",
    "DATE_TRUNC", "EXTRACT",
    "LAG", "LEAD", "ROW_NUMBER",
    "RANK", "DENSE_RANK",
    "CAST", "LOWER", "UPPER",
    "ABS", "CEIL", "FLOOR",
    "CURRENT_DATE", "CURRENT_TIMESTAMP"

}


SYNTAX_NOT_FUNCTIONS = (exp.Connector, exp.Case, exp.If)


def validate_sql(query: str) -> str:

    if not query.strip():
        raise ValueError("SQL cannot be empty")

    if len(query) > 10000:
        raise ValueError("SQL is too long")

    statements = sqlglot.parse(
        query,
        read="postgres"
    )

    if len(statements) != 1:
        raise ValueError(
            "Only one SQL statement is allowed"
        )

    statement = statements[0]

    if not isinstance(statement, exp.Select):
        raise ValueError(
            "Only SELECT queries are allowed"
        )

    for node in statement.walk():

        if type(node).__name__ in BLOCKED_EXPRESSIONS:
            raise ValueError(
                f"Blocked operation: {type(node).__name__}"
            )

    # Restrict functions, including anonymous
    # PostgreSQL function calls.

    for function in statement.find_all(exp.Func):

        # sqlglot models AND/OR and CASE ... WHEN as Func
        # subclasses. They are syntax, not function calls,
        # and cannot reach anything outside the query.
        if isinstance(function, SYNTAX_NOT_FUNCTIONS):
            continue

        if isinstance(function, exp.Anonymous):
            name = function.name.upper()
        else:
            name = function.sql_name().upper()

        if name not in ALLOWED_FUNCTIONS:
            raise ValueError(
                f"Function not allowed: {name}"
            )

    cte_names = {
        cte.alias_or_name.lower()
        for cte in statement.find_all(exp.CTE)
    }

    approved_table_found = False

    for table in statement.find_all(exp.Table):

        name = table.name.lower()
        schema = table.db.lower()

        if table.catalog:
            raise ValueError(
                "Catalog references are not allowed"
            )

        if name in cte_names and not schema:
            continue

        if schema != "enterprise":
            raise ValueError(
                "Only enterprise schema is allowed"
            )

        if name not in ALLOWED_TABLES:
            raise ValueError(
                f"Table not allowed: {name}"
            )

        approved_table_found = True

    if not approved_table_found:
        raise ValueError(
            "An approved business table is required"
        )

    return statement.sql(dialect="postgres")