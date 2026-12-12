"""MCP client for the enterprise data server.

Two layers:

- AsyncMCPClient: async context manager around one stdio
  session (launch server, initialise, list and call tools,
  close). Use it directly from async code.

- MCPClient: a synchronous facade for the LangGraph nodes,
  which are sync. It runs one AsyncMCPClient on a private
  event loop thread, so callers never nest asyncio.run.
  Calls have a timeout, and only transient errors of the
  read-only tools are retried, with backoff. A dead session
  is restarted on the next attempt.

Session objects never enter graph state; nodes get plain
dicts back.
"""

import asyncio
import atexit
import os
import sys
import threading
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import get_default_environment, stdio_client
from mcp.shared.exceptions import McpError

from config.settings import settings
from mcp_server.observability import configure_logging, log_event


PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Every tool on this server is read-only and idempotent,
# so a transient failure may be retried safely.
READ_ONLY_TOOLS = frozenset({
    "list_tables",
    "describe_table",
    "execute_readonly_sql",
    "search_documents",
    "get_document"
})

logger = configure_logging(settings.MCP_LOG_LEVEL)


class MCPToolError(Exception):

    def __init__(
        self,
        code: str,
        message: str,
        retryable: bool = False,
        tool: str | None = None,
        correlation_id: str | None = None
    ):

        super().__init__(f"[{code}] {message}")

        self.code = code

        self.message = message

        self.retryable = retryable

        self.tool = tool

        self.correlation_id = correlation_id

    def to_dict(self):

        return {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
            "tool": self.tool,
            "correlation_id": self.correlation_id
        }


@dataclass
class ToolCallResult:

    tool: str

    data: dict

    correlation_id: str | None

    duration_ms: float

    attempts: int = 1

    def record(self) -> dict:

        return {
            "tool": self.tool,
            "status": "ok",
            "correlation_id": self.correlation_id,
            "duration_ms": self.duration_ms,
            "attempts": self.attempts,
            "via": "mcp"
        }


# Settings the MCP server process needs. They are passed
# explicitly because the server starts with a minimal
# environment, and in a container there is no .env file for
# it to read. Only the two read-only database URLs are sent:
# never the admin or memory URLs, or the login secret.
SERVER_SETTINGS = (
    "AGENT_DATABASE_URL",
    "RESEARCH_DATABASE_URL",
    "MCP_TRANSPORT",
    "MCP_SQL_MAX_ROWS",
    "MCP_SQL_TIMEOUT_MS",
    "MCP_MAX_TOP_K",
    "MCP_LOG_LEVEL",
)

# Process settings passed through when present, so the
# embedding model loads from the image cache without network.
PASSTHROUGH = (
    "HF_HOME",
    "HF_HUB_OFFLINE",
    "TRANSFORMERS_OFFLINE",
    "DO_NOT_TRACK",
)


def server_environment() -> dict[str, str]:

    env = get_default_environment()

    for name in SERVER_SETTINGS:
        value = getattr(settings, name)
        if value not in ("", None):
            env[name] = str(value)

    for name in PASSTHROUGH:
        if name in os.environ:
            env[name] = os.environ[name]

    return env


def server_parameters(
    module: str | None = None,
    env: dict[str, str] | None = None
) -> StdioServerParameters:

    return StdioServerParameters(
        command=sys.executable,
        args=["-m", module or settings.MCP_SERVER_MODULE],
        cwd=str(PROJECT_ROOT),
        env=env if env is not None else server_environment()
    )


def normalise_result(tool: str, result) -> dict:
    """Turn a CallToolResult into the server's envelope."""

    if result.isError:

        text = " ".join(
            getattr(part, "text", "")
            for part in result.content
        )

        code = (
            "INVALID_ARGUMENT"
            if "validation error" in text.lower()
            else "INTERNAL"
        )

        # Argument validation messages describe the
        # caller's own input, so a short excerpt is safe.
        raise MCPToolError(
            code,
            text[:300] or "Tool call failed",
            retryable=False,
            tool=tool
        )

    payload = result.structuredContent

    if not isinstance(payload, dict) or "ok" not in payload:
        raise MCPToolError(
            "MALFORMED_RESPONSE",
            "Tool returned no structured envelope",
            tool=tool
        )

    if not payload["ok"]:

        error = payload.get("error") or {}

        raise MCPToolError(
            error.get("code", "INTERNAL"),
            error.get("message", "Tool call failed"),
            retryable=bool(error.get("retryable")),
            tool=tool,
            correlation_id=payload.get("correlation_id")
        )

    if not isinstance(payload.get("data"), dict):
        raise MCPToolError(
            "MALFORMED_RESPONSE",
            "Tool envelope has no data object",
            tool=tool,
            correlation_id=payload.get("correlation_id")
        )

    return payload


class AsyncMCPClient:

    def __init__(
        self,
        module: str | None = None,
        env: dict[str, str] | None = None,
        timeout_seconds: float | None = None,
        errlog=None
    ):

        self.params = server_parameters(module, env)

        # Where the server's stderr (its JSON logs) goes.
        self.errlog = errlog or sys.stderr

        self.timeout = timedelta(
            seconds=timeout_seconds
            or settings.MCP_TOOL_TIMEOUT_SECONDS
        )

        self._stack: AsyncExitStack | None = None

        self.session: ClientSession | None = None

    async def __aenter__(self):

        self._stack = AsyncExitStack()

        try:

            read, write = await self._stack.enter_async_context(
                stdio_client(self.params, errlog=self.errlog)
            )

            self.session = await self._stack.enter_async_context(
                ClientSession(
                    read,
                    write,
                    read_timeout_seconds=self.timeout
                )
            )

            await self.session.initialize()

        except BaseException:

            await self._stack.aclose()

            self.session = None

            raise

        return self

    async def __aexit__(self, *exc_info):

        self.session = None

        if self._stack is not None:
            await self._stack.aclose()

    async def list_tools(self) -> list[str]:

        result = await self.session.list_tools()

        return [tool.name for tool in result.tools]

    async def call_tool(
        self,
        tool: str,
        arguments: dict[str, Any] | None = None
    ) -> dict:

        result = await self.session.call_tool(
            tool,
            arguments or {},
            read_timeout_seconds=self.timeout
        )

        return normalise_result(tool, result)


def _transport_error(error: BaseException, tool: str):

    text = str(error).lower()

    if "timed out" in text or isinstance(error, TimeoutError):
        return MCPToolError(
            "MCP_TIMEOUT",
            "MCP tool call timed out",
            retryable=True,
            tool=tool
        )

    return MCPToolError(
        "MCP_UNAVAILABLE",
        "MCP server is unavailable",
        retryable=True,
        tool=tool
    )


@dataclass
class _Runtime:

    loop: asyncio.AbstractEventLoop

    thread: threading.Thread

    client: AsyncMCPClient | None = None

    stop: asyncio.Event | None = None

    owner: asyncio.Future | None = None

    lock: threading.Lock = field(default_factory=threading.Lock)


class MCPClient:
    """Synchronous MCP client with one persistent session."""

    def __init__(
        self,
        module: str | None = None,
        env: dict[str, str] | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        backoff_seconds: float = 0.5,
        errlog=None
    ):

        self.module = module

        self.errlog = errlog

        self.env = env

        self.timeout_seconds = (
            timeout_seconds
            or settings.MCP_TOOL_TIMEOUT_SECONDS
        )

        self.max_retries = (
            settings.MCP_MAX_RETRIES
            if max_retries is None
            else max_retries
        )

        self.backoff_seconds = backoff_seconds

        self._runtime: _Runtime | None = None

        self._closed = False

    # lifecycle

    def _ensure_loop(self) -> _Runtime:

        if self._runtime is None:

            loop = asyncio.new_event_loop()

            thread = threading.Thread(
                target=loop.run_forever,
                name="mcp-client-loop",
                daemon=True
            )

            thread.start()

            self._runtime = _Runtime(loop=loop, thread=thread)

        return self._runtime

    async def _hold_session(self, ready: asyncio.Future):
        """Own the session for its whole life, so it is
        opened and closed in the same task."""

        runtime = self._runtime

        try:

            async with AsyncMCPClient(
                self.module,
                self.env,
                self.timeout_seconds,
                self.errlog
            ) as client:

                runtime.client = client

                runtime.stop = asyncio.Event()

                ready.set_result(True)

                await runtime.stop.wait()

        except BaseException as error:  # noqa: BLE001

            if not ready.done():
                ready.set_exception(error)

        finally:

            runtime.client = None

    def _start_session(self):

        runtime = self._ensure_loop()

        async def start():

            ready = runtime.loop.create_future()

            runtime.owner = asyncio.ensure_future(
                self._hold_session(ready)
            )

            await asyncio.wait_for(
                ready,
                timeout=self.timeout_seconds
            )

        try:

            asyncio.run_coroutine_threadsafe(
                start(),
                runtime.loop
            ).result(self.timeout_seconds + 5)

        except Exception as error:  # noqa: BLE001

            self._stop_session()

            raise MCPToolError(
                "MCP_UNAVAILABLE",
                "MCP server failed to start",
                retryable=True
            ) from error

    def _stop_session(self):

        runtime = self._runtime

        if runtime is None:
            return

        async def stop():

            if runtime.stop is not None:
                runtime.stop.set()

            if runtime.owner is not None:

                try:
                    await asyncio.wait_for(
                        runtime.owner,
                        timeout=10
                    )
                except BaseException:  # noqa: BLE001
                    runtime.owner.cancel()

            runtime.owner = None

            runtime.stop = None

            runtime.client = None

        try:
            asyncio.run_coroutine_threadsafe(
                stop(),
                runtime.loop
            ).result(15)
        except Exception:  # noqa: BLE001
            pass

    def start(self) -> "MCPClient":

        if self._closed:
            raise RuntimeError("MCPClient is closed")

        runtime = self._ensure_loop()

        with runtime.lock:

            if runtime.client is None:
                self._start_session()

        return self

    def close(self):

        if self._runtime is None:
            self._closed = True
            return

        self._stop_session()

        runtime = self._runtime

        runtime.loop.call_soon_threadsafe(runtime.loop.stop)

        runtime.thread.join(timeout=5)

        runtime.loop.close()

        self._runtime = None

        self._closed = True

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc_info):
        self.close()

    # calls

    def _call_once(self, tool, arguments) -> dict:

        self.start()

        runtime = self._runtime

        client = runtime.client

        if client is None:
            raise MCPToolError(
                "MCP_UNAVAILABLE",
                "MCP session is not open",
                retryable=True,
                tool=tool
            )

        future = asyncio.run_coroutine_threadsafe(
            client.call_tool(tool, arguments),
            runtime.loop
        )

        try:

            return future.result(self.timeout_seconds + 5)

        except MCPToolError:
            raise

        except (McpError, OSError, TimeoutError) as error:

            future.cancel()

            raise _transport_error(error, tool) from error

        except Exception as error:  # noqa: BLE001

            # Closed or broken streams mean the server
            # process is gone.
            future.cancel()

            raise _transport_error(error, tool) from error

    def call(
        self,
        tool: str,
        arguments: dict[str, Any] | None = None
    ) -> ToolCallResult:

        attempts = 0

        start = time.perf_counter()

        while True:

            attempts += 1

            try:

                payload = self._call_once(tool, arguments)

                result = ToolCallResult(
                    tool=tool,
                    data=payload["data"],
                    correlation_id=payload.get("correlation_id"),
                    duration_ms=round(
                        (time.perf_counter() - start) * 1000,
                        1
                    ),
                    attempts=attempts
                )

                log_event(
                    logger,
                    side="client",
                    tool=tool,
                    correlation_id=result.correlation_id,
                    status="ok",
                    duration_ms=result.duration_ms,
                    retries=attempts - 1
                )

                return result

            except MCPToolError as error:

                can_retry = (
                    error.retryable
                    and tool in READ_ONLY_TOOLS
                    and attempts <= self.max_retries
                )

                log_event(
                    logger,
                    side="client",
                    tool=tool,
                    correlation_id=error.correlation_id,
                    status="error",
                    error_code=error.code,
                    retries=attempts - 1,
                    will_retry=can_retry
                )

                if not can_retry:

                    error.attempts = attempts

                    raise

                if error.code in (
                    "MCP_UNAVAILABLE",
                    "MCP_TIMEOUT"
                ):
                    # Restart the session before retrying.
                    self._stop_session()

                time.sleep(
                    self.backoff_seconds
                    * (2 ** (attempts - 1))
                )

    def list_tools(self) -> list[str]:

        self.start()

        runtime = self._runtime

        return asyncio.run_coroutine_threadsafe(
            runtime.client.list_tools(),
            runtime.loop
        ).result(self.timeout_seconds)


_default_client: MCPClient | None = None

_default_lock = threading.Lock()


def get_mcp_client() -> MCPClient:
    """Process-wide client, started lazily and closed at
    exit."""

    global _default_client

    with _default_lock:

        if _default_client is None:

            _default_client = MCPClient()

            atexit.register(shutdown_mcp_client)

        return _default_client


def shutdown_mcp_client():

    global _default_client

    with _default_lock:

        if _default_client is not None:

            _default_client.close()

            _default_client = None
