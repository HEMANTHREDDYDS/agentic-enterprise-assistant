"""FastAPI service for the enterprise assistant.

    uvicorn backend.main:app --host 127.0.0.1 --port 8000

Every endpoint except /health and /auth/token needs a bearer
token. The caller's identity always comes from the token,
never from the request body, so a reviewer cannot approve as
someone else. Thread access follows the runner's rules:
unknown and foreign threads both return 404.
"""

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, ConfigDict, Field

from backend.auth import (
    AuthError,
    User,
    approver_check,
    authenticate,
    create_token,
    require_secret,
    user_from_token,
)
from config.settings import settings
from memory.connection import memory_url
from memory.security import AccessDenied, ApprovalError, parse_uuid
from tools.report_generator import REPORT_DIRECTORY
from workflows.persistent_runner import MAX_QUESTION_LENGTH, EnterpriseRunner


log = logging.getLogger("backend")

REPORTS_ROOT = REPORT_DIRECTORY.resolve()

ERROR_STATUS = {
    "THREAD_BUSY": 409,
    "APPROVAL_PENDING": 409,
    "RECOVERY_NEEDED": 409,
    "NO_PENDING_APPROVAL": 409,
    "STALE_APPROVAL": 409,
    "REPORT_CHANGED": 409,
    "REPLAYED_DECISION": 409,
    "NOTHING_TO_RECOVER": 409,
}


# ---------------------------------------------------------------
# Request and response bodies (unknown fields are rejected)
# ---------------------------------------------------------------

class Strict(BaseModel):

    model_config = ConfigDict(extra="forbid")


class ThreadCreate(Strict):

    title: str = Field(default="", max_length=200)


class Question(Strict):

    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)


class Decision(Strict):

    request_id: str = Field(min_length=36, max_length=36)
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: Literal["approved", "rejected"]
    reason: str = Field(default="", max_length=1000)


class MemoryCreate(Strict):

    kind: Literal["preference", "project_context"]
    content: str = Field(min_length=1, max_length=2000)


# ---------------------------------------------------------------
# App
# ---------------------------------------------------------------

def create_app(database_url: str | None = None) -> FastAPI:

    require_secret()

    @asynccontextmanager
    async def lifespan(app: FastAPI):

        url = database_url or memory_url()

        from memory.connection import create_memory_engine

        auth_engine = create_memory_engine(url)

        app.state.auth_engine = auth_engine
        app.state.runner = EnterpriseRunner(
            url, approver_check=approver_check(auth_engine)
        )

        try:
            yield
        finally:
            app.state.runner.close()
            auth_engine.dispose()

            from mcp_server.client import shutdown_mcp_client

            shutdown_mcp_client()

    production = settings.APP_ENV == "production"

    app = FastAPI(
        title="Agentic Enterprise Assistant API",
        version="1.0",
        lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None,
        openapi_url=None if production else "/openapi.json",
    )

    oauth2 = OAuth2PasswordBearer(tokenUrl="/auth/token")

    def runner(request: Request) -> EnterpriseRunner:
        return request.app.state.runner

    def current_user(
        request: Request, token: str = Depends(oauth2)
    ) -> User:

        try:
            return user_from_token(request.app.state.auth_engine, token)
        except AuthError as error:
            raise HTTPException(
                401, str(error), headers={"WWW-Authenticate": "Bearer"}
            ) from None

    # ---------------- middleware and errors ----------------

    @app.middleware("http")
    async def guard(request: Request, call_next):

        length = request.headers.get("content-length")

        if length and length.isdigit() and int(length) > settings.API_MAX_BODY_BYTES:
            return _error(413, "PAYLOAD_TOO_LARGE", "Request body too large")

        response = await call_next(request)

        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"

        return response

    @app.exception_handler(AccessDenied)
    async def _denied(request, error):
        return _error(404, "NOT_FOUND", "Not found")

    @app.exception_handler(ApprovalError)
    async def _approval(request, error):
        return _error(
            ERROR_STATUS.get(error.code, 400), error.code, error.message
        )

    @app.exception_handler(ValueError)
    async def _invalid(request, error):
        return _error(400, "INVALID_REQUEST", str(error)[:300])

    @app.exception_handler(Exception)
    async def _internal(request, error):
        reference = uuid4().hex[:12]
        log.exception("Unhandled error %s", reference)
        return _error(
            500, "INTERNAL_ERROR",
            f"Internal error (reference {reference})"
        )

    # ---------------- public ----------------

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/auth/token")
    def login(
        request: Request,
        form: OAuth2PasswordRequestForm = Depends()
    ):
        try:
            user = authenticate(
                request.app.state.auth_engine, form.username, form.password
            )
        except AuthError as error:
            raise HTTPException(
                401, str(error), headers={"WWW-Authenticate": "Bearer"}
            ) from None

        token, lifetime = create_token(user.user_id)

        return {
            "access_token": token,
            "token_type": "bearer",
            "expires_in": lifetime,
            "user_id": user.user_id,
            "role": user.role,
        }

    # ---------------- user ----------------

    @app.get("/me")
    def me(user: User = Depends(current_user)):
        return {"user_id": user.user_id, "role": user.role}

    # ---------------- threads ----------------

    @app.get("/threads")
    def list_threads(
        user: User = Depends(current_user),
        r: EnterpriseRunner = Depends(runner)
    ):
        return {"threads": _jsonable(r.list_threads(user.user_id))}

    @app.post("/threads", status_code=201)
    def create_thread(
        body: ThreadCreate,
        user: User = Depends(current_user),
        r: EnterpriseRunner = Depends(runner)
    ):
        return {"thread_id": r.create_thread(user.user_id, body.title)}

    @app.get("/threads/{thread_id}/messages")
    def messages(
        thread_id: str,
        user: User = Depends(current_user),
        r: EnterpriseRunner = Depends(runner)
    ):
        return {"messages": _jsonable(r.history(user.user_id, thread_id))}

    @app.post("/threads/{thread_id}/questions")
    def ask(
        thread_id: str,
        body: Question,
        user: User = Depends(current_user),
        r: EnterpriseRunner = Depends(runner)
    ):
        return _jsonable(r.ask(user.user_id, thread_id, body.question))

    @app.post("/threads/{thread_id}/recover")
    def recover(
        thread_id: str,
        user: User = Depends(current_user),
        r: EnterpriseRunner = Depends(runner)
    ):
        return _jsonable(r.recover(user.user_id, thread_id))

    # ---------------- approval ----------------

    @app.get("/approvals")
    def approvals(
        user: User = Depends(current_user),
        r: EnterpriseRunner = Depends(runner)
    ):
        return {"pending": r.pending_for_reviewer(user.user_id)}

    @app.get("/threads/{thread_id}/approval")
    def pending(
        thread_id: str,
        user: User = Depends(current_user),
        r: EnterpriseRunner = Depends(runner)
    ):
        pending = r.pending_approval(user.user_id, thread_id)

        return {
            "pending_approval": _jsonable(pending),
            "can_decide": bool(pending) and r.can_decide(
                user.user_id, thread_id
            ),
        }

    @app.post("/threads/{thread_id}/approval")
    def decide(
        thread_id: str,
        body: Decision,
        user: User = Depends(current_user),
        r: EnterpriseRunner = Depends(runner)
    ):
        # The reviewer is the authenticated user; the body
        # has no reviewer field and extra fields are refused.
        return _jsonable(r.submit_approval(
            user.user_id,
            thread_id,
            parse_uuid(body.request_id, "request_id"),
            body.digest,
            body.decision,
            body.reason
        ))

    # ---------------- exports ----------------

    @app.get("/threads/{thread_id}/exports")
    def exports(
        thread_id: str,
        user: User = Depends(current_user),
        r: EnterpriseRunner = Depends(runner)
    ):
        items = r.exports(user.user_id, thread_id)

        return {"exports": [
            {k: v for k, v in item.items() if not k.endswith("_path")}
            for item in items
        ]}

    @app.get("/threads/{thread_id}/exports/{request_id}/{fmt}")
    def download(
        thread_id: str,
        request_id: str,
        fmt: Literal["pdf", "md"],
        user: User = Depends(current_user),
        r: EnterpriseRunner = Depends(runner)
    ):
        request_id = parse_uuid(request_id, "request_id")

        for item in r.exports(user.user_id, thread_id):

            if item["request_id"] != request_id:
                continue

            path = Path(
                item["pdf_path" if fmt == "pdf" else "markdown_path"]
            ).resolve()

            if path.parent != REPORTS_ROOT or not path.is_file():
                break

            return FileResponse(
                path,
                media_type=(
                    "application/pdf" if fmt == "pdf" else "text/markdown"
                ),
                filename=path.name,
            )

        raise AccessDenied("Unknown export")

    # ---------------- operations ----------------

    @app.get("/ops/metrics")
    def ops_metrics(
        days: int = 7,
        user: User = Depends(current_user),
        r: EnterpriseRunner = Depends(runner)
    ):
        # Operational data covers every user's runs, so only
        # approvers may read it.
        if user.role != "approver":
            return _error(403, "FORBIDDEN", "Approver role required")

        return _jsonable(r.metrics_summary(days))

    # ---------------- long-term memory ----------------

    @app.get("/memories")
    def list_memories(
        user: User = Depends(current_user),
        r: EnterpriseRunner = Depends(runner)
    ):
        return {"memories": _jsonable(r.list_memories(user.user_id))}

    @app.post("/memories", status_code=201)
    def save_memory(
        body: MemoryCreate,
        user: User = Depends(current_user),
        r: EnterpriseRunner = Depends(runner)
    ):
        return {"memory_id": r.save_memory(
            user.user_id, body.kind, body.content
        )}

    @app.delete("/memories/{memory_id}", status_code=204)
    def delete_memory(
        memory_id: str,
        user: User = Depends(current_user),
        r: EnterpriseRunner = Depends(runner)
    ):
        if not r.delete_memory(user.user_id, parse_uuid(memory_id, "memory_id")):
            raise AccessDenied("Unknown memory")

    return app


def _error(status: int, code: str, message: str) -> JSONResponse:

    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message}},
        headers={"Cache-Control": "no-store"},
    )


def _jsonable(value):

    from fastapi.encoders import jsonable_encoder

    return jsonable_encoder(value)


def __getattr__(name):
    # `uvicorn backend.main:app` builds the app lazily, so
    # importing this module (tests, tools) needs no secret.
    if name == "app":
        return create_app()
    raise AttributeError(name)


if __name__ == "__main__":

    import uvicorn

    uvicorn.run(
        "backend.main:create_app",
        factory=True,
        host=settings.API_HOST,
        port=settings.API_PORT,
    )
