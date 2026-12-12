"""Phase 6 integration tests over a real local stdio MCP
server and the local PostgreSQL/pgvector database.

Read-only throughout: nothing is written to the database.
"""

import json

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from config.settings import settings
from database.agent_connection import agent_engine
from database.research_connection import research_engine
from mcp_server.client import AsyncMCPClient, MCPClient, MCPToolError

# Needs the local PostgreSQL database or Ollama; skipped in CI.
pytestmark = pytest.mark.integration


EXPECTED_TOOLS = {
    "list_tables",
    "describe_table",
    "execute_readonly_sql",
    "search_documents",
    "get_document"
}

# Known values of the loaded Telco fixture data.
CHURN_FIXTURE = {
    "Month-to-month": 3875,
    "One year": 1473,
    "Two year": 1695
}

UNREACHABLE_DB = (
    "postgresql+psycopg://nobody:FakeSecretPw123"
    "@127.0.0.1:1/none"
)


@pytest.fixture(scope="module")
def client():

    with MCPClient() as mcp_client:
        yield mcp_client


# Protocol lifecycle

@pytest.mark.asyncio
async def test_async_client_initialise_list_call_close():

    async with AsyncMCPClient() as mcp_client:

        names = set(await mcp_client.list_tools())

        assert names == EXPECTED_TOOLS

        tools = (await mcp_client.session.list_tools()).tools

        for tool in tools:
            assert tool.annotations.readOnlyHint is True
            assert tool.annotations.destructiveHint is False
            assert tool.description

        payload = await mcp_client.call_tool("list_tables")

        assert payload["ok"] is True

    # Closed after the context manager exits.
    assert mcp_client.session is None


# Tool contracts

def test_list_tables_returns_only_approved(client):

    data = client.call("list_tables").data

    names = {table["name"] for table in data["tables"]}

    assert "enterprise.v_churn_summary" in names

    assert "enterprise.documents" not in names

    assert all(name.startswith("enterprise.") for name in names)


def test_describe_table(client):

    data = client.call(
        "describe_table",
        {"table_name": "enterprise.v_churn_summary"}
    ).data

    columns = [column["name"] for column in data["columns"]]

    assert columns[:4] == [
        "contract",
        "total_customers",
        "churned_customers",
        "churn_rate"
    ]


def test_execute_readonly_sql_matches_fixture(client):

    result = client.call(
        "execute_readonly_sql",
        {
            "query": (
                "SELECT contract, total_customers "
                "FROM enterprise.v_churn_summary"
            )
        }
    )

    records = {
        row["contract"]: row["total_customers"]
        for row in result.data["records"]
    }

    assert records == CHURN_FIXTURE

    assert result.data["truncated"] is False

    assert result.correlation_id


def test_execute_readonly_sql_truncates(client):

    data = client.call(
        "execute_readonly_sql",
        {
            "query": "SELECT customer_id FROM enterprise.customers",
            "max_rows": 3
        }
    ).data

    assert data["row_count"] == 3

    assert data["truncated"] is True


def test_search_documents_returns_provenance(client):

    data = client.call(
        "search_documents",
        {"query": "maximum retention discount", "top_k": 3}
    ).data

    assert data["distance_metric"] == "cosine"

    assert data["untrusted_content"] is True

    top = data["results"][0]

    assert top["document_name"] == "customer_retention_policy.txt"

    assert isinstance(top["document_id"], int)

    assert 0 < top["similarity"] <= 1

    similarities = [r["similarity"] for r in data["results"]]

    assert similarities == sorted(similarities, reverse=True)


def test_search_documents_type_filter(client):

    data = client.call(
        "search_documents",
        {"query": "refund", "document_types": ["txt"]}
    ).data

    assert all(r["document_type"] == "txt" for r in data["results"])

    with pytest.raises(MCPToolError) as error:
        client.call(
            "search_documents",
            {"query": "refund", "document_types": ["secret"]}
        )

    assert error.value.code == "INVALID_ARGUMENT"


def test_get_document(client):

    found = client.call(
        "search_documents",
        {"query": "refund approval", "top_k": 1}
    ).data["results"][0]

    data = client.call(
        "get_document",
        {"document_id": found["document_id"]}
    ).data

    assert data["document_name"] == found["document_name"]

    assert data["content"] == found["content"]


# Adversarial input over the protocol

@pytest.mark.parametrize(
    "tool, arguments, code",
    [
        ("execute_readonly_sql",
         {"query": "DELETE FROM enterprise.customers"},
         "SQL_REJECTED"),
        ("execute_readonly_sql",
         {"query": "SELECT 1 FROM enterprise.customers; "
                   "DROP TABLE enterprise.sales"},
         "SQL_REJECTED"),
        ("execute_readonly_sql",
         {"query": "WITH x AS (DELETE FROM enterprise.sales "
                   "RETURNING *) SELECT * FROM x"},
         "SQL_REJECTED"),
        ("execute_readonly_sql",
         {"query": "SELECT * FROM enterprise.documents"},
         "SQL_REJECTED"),
        ("execute_readonly_sql",
         {"query": "SELECT pg_sleep(30) FROM enterprise.customers"},
         "SQL_REJECTED"),
        ("execute_readonly_sql",
         {"query": "SELECT contract FROM enterprise.customers",
          "max_rows": 100000},
         "INVALID_ARGUMENT"),
        ("describe_table",
         {"table_name": "pg_catalog.pg_authid"},
         "PERMISSION_DENIED"),
        ("search_documents",
         {"query": "refunds", "top_k": 500},
         "INVALID_ARGUMENT"),
        ("search_documents",
         {"query": "refunds", "top_k": "five"},
         "INVALID_ARGUMENT"),
        ("get_document",
         {"document_id": -1},
         "INVALID_ARGUMENT"),
        ("get_document",
         {"document_id": 99999999},
         "NOT_FOUND"),
    ]
)
def test_adversarial_calls_rejected(client, tool, arguments, code):

    with pytest.raises(MCPToolError) as error:
        client.call(tool, arguments)

    assert error.value.code == code


def test_statement_timeout_enforced():

    heavy = (
        "SELECT COUNT(*) FROM enterprise.customers a "
        "CROSS JOIN enterprise.customers b "
        "CROSS JOIN enterprise.sales c"
    )

    with MCPClient(env={"MCP_SQL_TIMEOUT_MS": "50"}) as client:

        with pytest.raises(MCPToolError) as error:
            client.call("execute_readonly_sql", {"query": heavy})

    assert error.value.code == "QUERY_TIMEOUT"


# Failures and recovery

def test_database_unavailable_is_retried_then_reported():

    with MCPClient(
        env={"AGENT_DATABASE_URL": UNREACHABLE_DB},
        max_retries=1,
        backoff_seconds=0
    ) as client:

        with pytest.raises(MCPToolError) as error:
            client.call("list_tables")

    assert error.value.code == "DB_UNAVAILABLE"

    assert error.value.retryable is True

    assert error.value.attempts == 2


def test_server_startup_failure_is_reported():

    client = MCPClient(
        module="mcp_server.does_not_exist",
        max_retries=1,
        backoff_seconds=0,
        timeout_seconds=20
    )

    try:

        with pytest.raises(MCPToolError) as error:
            client.call("list_tables")

    finally:

        client.close()

    assert error.value.code == "MCP_UNAVAILABLE"

    assert error.value.attempts == 2


def test_no_credentials_in_logs_or_results(tmp_path, capfd):

    secrets = {"FakeSecretPw123"}

    for url in (
        settings.AGENT_DATABASE_URL,
        settings.RESEARCH_DATABASE_URL,
        settings.DATABASE_URL
    ):

        password = make_url(url).password

        if password:
            secrets.add(password)

    outputs = []

    server_log = (tmp_path / "server.log").open("w+")

    with MCPClient(errlog=server_log) as client:

        outputs.append(json.dumps(client.call("list_tables").data))

        outputs.append(json.dumps(client.call(
            "search_documents",
            {"query": "refund"}
        ).data))

        for arguments in (
            {"query": "SELECT * FROM pg_catalog.pg_shadow"},
            {"query": "SELECT contract FROM enterprise.nope"}
        ):

            try:
                client.call("execute_readonly_sql", arguments)
            except MCPToolError as error:
                outputs.append(json.dumps(error.to_dict()))

    with MCPClient(
        env={"AGENT_DATABASE_URL": UNREACHABLE_DB},
        max_retries=0,
        errlog=server_log
    ) as client:

        try:
            client.call("list_tables")
        except MCPToolError as error:
            outputs.append(json.dumps(error.to_dict()))

    server_log.seek(0)

    server_output = server_log.read()

    server_log.close()

    captured = capfd.readouterr()

    combined = "\n".join(
        outputs
        + [server_output, captured.out, captured.err]
    )

    # The server logged tool events, including the errors.
    assert "server_start" in server_output

    assert '"error_code": "DB_UNAVAILABLE"' in server_output

    for secret in secrets:
        assert secret not in combined


# Read-only enforcement by the database itself,
# independent of the SQL parser

def test_agent_role_cannot_write_even_in_read_write_transaction():

    with agent_engine.connect() as connection:

        with pytest.raises(DBAPIError) as error:
            connection.execute(text(
                "INSERT INTO enterprise.sales "
                "(customer_id) VALUES ('x')"
            ))

        assert error.value.orig.sqlstate == "25006"

        connection.rollback()

        connection.execute(text("SET TRANSACTION READ WRITE"))

        with pytest.raises(DBAPIError) as error:
            connection.execute(text(
                "UPDATE enterprise.customers "
                "SET tenure = tenure WHERE FALSE"
            ))

        assert error.value.orig.sqlstate == "42501"

        connection.rollback()


def test_agent_role_cannot_read_documents_or_catalog_secrets():

    with agent_engine.connect() as connection:

        for query in (
            "SELECT 1 FROM enterprise.documents",
            "SELECT 1 FROM pg_catalog.pg_authid"
        ):

            with pytest.raises(DBAPIError) as error:
                connection.execute(text(query))

            assert error.value.orig.sqlstate == "42501"

            connection.rollback()


def test_research_role_cannot_write_documents():

    with research_engine.connect() as connection:

        connection.execute(text("SET TRANSACTION READ WRITE"))

        with pytest.raises(DBAPIError) as error:
            connection.execute(text(
                "UPDATE enterprise.documents "
                "SET content = content WHERE FALSE"
            ))

        assert error.value.orig.sqlstate == "42501"

        connection.rollback()


def test_research_role_cannot_read_business_tables():

    with research_engine.connect() as connection:

        with pytest.raises(DBAPIError) as error:
            connection.execute(text(
                "SELECT 1 FROM enterprise.customers"
            ))

        assert error.value.orig.sqlstate == "42501"

        connection.rollback()
