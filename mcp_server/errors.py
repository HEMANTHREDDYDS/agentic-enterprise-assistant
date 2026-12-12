"""Safe error model shared by the MCP server and client.

Errors leave the server as a code, a short safe message and
a retryable flag. Database messages, SQL text, stack traces
and connection details are never included.
"""

from sqlalchemy.exc import DBAPIError, OperationalError

from sqlglot.errors import SqlglotError


# code -> retryable
ERROR_CODES = {

    "INVALID_ARGUMENT": False,

    "SQL_REJECTED": False,

    "NOT_FOUND": False,

    "PERMISSION_DENIED": False,

    "READ_ONLY_VIOLATION": False,

    "QUERY_TIMEOUT": False,

    "QUERY_FAILED": False,

    "EMBEDDING_FAILED": False,

    "DB_UNAVAILABLE": True,

    "MCP_UNAVAILABLE": True,

    "MCP_TIMEOUT": True,

    "MALFORMED_RESPONSE": False,

    "INTERNAL": False

}


class ToolError(Exception):

    def __init__(
        self,
        code: str,
        message: str,
        retryable: bool | None = None
    ):

        if code not in ERROR_CODES:
            code = "INTERNAL"

        super().__init__(message)

        self.code = code

        self.message = message

        self.retryable = (
            ERROR_CODES[code]
            if retryable is None
            else retryable
        )

    def to_dict(self):

        return {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable
        }


def _sqlstate(error: DBAPIError) -> str | None:

    return getattr(
        getattr(error, "orig", None),
        "sqlstate",
        None
    )


def map_exception(error: BaseException) -> ToolError:
    """Convert any exception into a safe ToolError."""

    if isinstance(error, ToolError):
        return error

    if isinstance(error, SqlglotError):
        return ToolError(
            "SQL_REJECTED",
            "SQL could not be parsed as a single "
            "PostgreSQL SELECT statement"
        )

    if isinstance(error, DBAPIError):

        state = _sqlstate(error)

        if state == "57014":
            return ToolError(
                "QUERY_TIMEOUT",
                "Query exceeded the statement timeout"
            )

        if state == "42501":
            return ToolError(
                "PERMISSION_DENIED",
                "The read-only role is not permitted "
                "to access that object"
            )

        if state == "25006":
            return ToolError(
                "READ_ONLY_VIOLATION",
                "Write operations are not permitted"
            )

        # Connection failures carry no SQLSTATE or a
        # class 08 (connection exception) / 57P0x code.
        if isinstance(error, OperationalError) and (
            state is None
            or state.startswith("08")
            or state.startswith("57P")
        ):
            return ToolError(
                "DB_UNAVAILABLE",
                "Database is unavailable"
            )

        return ToolError(
            "QUERY_FAILED",
            "Query failed in the database"
            + (f" (SQLSTATE {state})" if state else "")
        )

    if isinstance(error, TimeoutError):
        return ToolError(
            "MCP_TIMEOUT",
            "Tool call timed out"
        )

    return ToolError(
        "INTERNAL",
        "Internal tool error"
    )
