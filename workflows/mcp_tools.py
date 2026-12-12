"""Tool gateway used by the LangGraph nodes.

With MCP_ENABLED=true (default) every database query and
document search goes through the local MCP server. With
MCP_ENABLED=false the nodes call the Phase 5 functions
directly.

A ToolGateway is created per node execution. It records each
call (tool, correlation id, duration, attempts, status) so
the node can put the records in state["tool_calls"], and it
attaches provenance to every result. MCP failures are
raised, never replaced with fabricated data: the node's
existing fail_task / retry logic handles them.
"""

from config.settings import settings

from mcp_server.client import MCPToolError, get_mcp_client


class ToolGateway:

    def __init__(self, use_mcp: bool | None = None, client=None):

        self.use_mcp = (
            settings.MCP_ENABLED
            if use_mcp is None
            else use_mcp
        )

        self._client = client

        self.calls: list[dict] = []

    @property
    def client(self):

        if self._client is None:
            self._client = get_mcp_client()

        return self._client

    def _call(self, tool: str, arguments: dict):

        try:

            result = self.client.call(tool, arguments)

        except MCPToolError as error:

            self.calls.append({
                "tool": tool,
                "status": "error",
                "error_code": error.code,
                "correlation_id": error.correlation_id,
                "attempts": getattr(error, "attempts", 1),
                "via": "mcp"
            })

            raise

        self.calls.append(result.record())

        return result

    def execute_sql(self, query: str) -> dict:
        """Drop-in replacement for tools.sql_executor.execute_sql."""

        if not self.use_mcp:

            from tools.sql_executor import execute_sql

            result = execute_sql(query)

            result["provenance"] = {"via": "direct"}

            return result

        result = self._call(
            "execute_readonly_sql",
            {"query": query}
        )

        return {

            **result.data,

            "provenance": {
                "via": "mcp",
                "tool": "execute_readonly_sql",
                "correlation_id": result.correlation_id
            }

        }

    def search_documents(
        self,
        query: str,
        top_k: int = 5
    ) -> list[dict]:

        if not self.use_mcp:

            from rag.retriever import retrieve_documents

            return [

                {
                    **document,
                    "provenance": {"via": "direct"}
                }

                for document in retrieve_documents(
                    query,
                    top_k=top_k
                )

            ]

        result = self._call(
            "search_documents",
            {"query": query, "top_k": top_k}
        )

        return [

            {

                **document,

                "provenance": {
                    "via": "mcp",
                    "tool": "search_documents",
                    "correlation_id": result.correlation_id,
                    "distance_metric":
                        result.data["distance_metric"]
                }

            }

            for document in result.data["results"]

        ]
