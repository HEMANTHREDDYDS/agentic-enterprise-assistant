"""MCP smoke test: start the server, list tools, call each
tool once, try one blocked query, then shut down.

Run:  python -m mcp_server.smoke_test
"""

from mcp_server.client import MCPClient, MCPToolError


def main() -> int:

    checks = []

    with MCPClient() as client:

        tools = client.list_tools()

        checks.append(("list tools", len(tools) == 5, tools))

        tables = client.call("list_tables").data

        checks.append((
            "list_tables",
            tables["count"] > 0,
            f"{tables['count']} approved tables/views"
        ))

        columns = client.call(
            "describe_table",
            {"table_name": "enterprise.v_churn_summary"}
        ).data["columns"]

        checks.append((
            "describe_table",
            bool(columns),
            [column["name"] for column in columns]
        ))

        sql = client.call(
            "execute_readonly_sql",
            {
                "query": (
                    "SELECT contract, churn_rate "
                    "FROM enterprise.v_churn_summary "
                    "ORDER BY churn_rate DESC"
                )
            }
        )

        checks.append((
            "execute_readonly_sql",
            sql.data["row_count"] > 0,
            sql.data["records"]
        ))

        search = client.call(
            "search_documents",
            {"query": "maximum retention discount", "top_k": 3}
        ).data["results"]

        checks.append((
            "search_documents",
            bool(search),
            [
                (r["document_name"], r["similarity"])
                for r in search
            ]
        ))

        if search:

            document = client.call(
                "get_document",
                {"document_id": search[0]["document_id"]}
            ).data

            checks.append((
                "get_document",
                document["document_id"]
                == search[0]["document_id"],
                document["document_name"]
            ))

        try:

            client.call(
                "execute_readonly_sql",
                {"query": "DELETE FROM enterprise.customers"}
            )

            checks.append(("blocked write", False, "ALLOWED"))

        except MCPToolError as error:

            checks.append((
                "blocked write",
                error.code == "SQL_REJECTED",
                error.code
            ))

    failed = 0

    for name, passed, detail in checks:

        failed += not passed

        print(
            f"[{'PASS' if passed else 'FAIL'}] {name}: {detail}"
        )

    print(
        f"\n{len(checks) - failed}/{len(checks)} checks passed"
    )

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
