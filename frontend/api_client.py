"""Thin HTTP client for the assistant API.

The Streamlit app talks only to the API; it never touches
the databases, the graph or the model directly.
"""

from dataclasses import dataclass

import requests

from config.settings import settings


class ApiError(Exception):

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass
class Session:

    token: str
    user_id: str
    role: str


class ApiClient:

    def __init__(self, base_url: str | None = None, http=None):

        self.base_url = (base_url or settings.API_BASE_URL).rstrip("/")
        self.http = http or requests.Session()
        self.timeout = settings.API_REQUEST_TIMEOUT_SECONDS

    # ------------------------------------------------------------

    def _request(self, method, path, token=None, **kwargs):

        headers = kwargs.pop("headers", {})

        if token:
            headers["Authorization"] = f"Bearer {token}"

        try:
            response = self.http.request(
                method, self.base_url + path,
                headers=headers, timeout=self.timeout, **kwargs
            )
        except requests.RequestException:
            raise ApiError(
                0, "API_UNAVAILABLE",
                "Cannot reach the API. Is it running?"
            ) from None

        if response.status_code >= 400:
            raise _error(response)

        return response

    def _json(self, method, path, token=None, **kwargs):

        response = self._request(method, path, token, **kwargs)

        return response.json() if response.content else {}

    # ------------------------------------------------------------

    def login(self, user_id: str, password: str) -> Session:

        body = self._json(
            "POST", "/auth/token",
            data={"username": user_id, "password": password},
        )

        return Session(body["access_token"], body["user_id"], body["role"])

    def threads(self, token):
        return self._json("GET", "/threads", token)["threads"]

    def create_thread(self, token, title=""):
        return self._json(
            "POST", "/threads", token, json={"title": title}
        )["thread_id"]

    def messages(self, token, thread_id):
        return self._json(
            "GET", f"/threads/{thread_id}/messages", token
        )["messages"]

    def ask(self, token, thread_id, question):
        return self._json(
            "POST", f"/threads/{thread_id}/questions", token,
            json={"question": question},
        )

    def recover(self, token, thread_id):
        return self._json("POST", f"/threads/{thread_id}/recover", token)

    def pending(self, token, thread_id):
        body = self._json(
            "GET", f"/threads/{thread_id}/approval", token
        )
        pending = body["pending_approval"]
        if pending:
            pending = {**pending,
                       "can_decide": body.get("can_decide", True)}
        return pending

    def approvals(self, token):
        return self._json("GET", "/approvals", token)["pending"]

    def decide(self, token, thread_id, pending, decision, reason=""):
        return self._json(
            "POST", f"/threads/{thread_id}/approval", token,
            json={
                "request_id": pending["request_id"],
                "digest": pending["digest"],
                "decision": decision,
                "reason": reason,
            },
        )

    def exports(self, token, thread_id):
        return self._json(
            "GET", f"/threads/{thread_id}/exports", token
        )["exports"]

    def download(self, token, thread_id, request_id, fmt) -> bytes:
        return self._request(
            "GET", f"/threads/{thread_id}/exports/{request_id}/{fmt}", token
        ).content

    def memories(self, token):
        return self._json("GET", "/memories", token)["memories"]

    def save_memory(self, token, kind, content):
        return self._json(
            "POST", "/memories", token,
            json={"kind": kind, "content": content},
        )["memory_id"]

    def delete_memory(self, token, memory_id):
        self._request("DELETE", f"/memories/{memory_id}", token)


def _error(response) -> ApiError:

    try:
        body = response.json()
    except ValueError:
        body = {}

    if "error" in body:
        return ApiError(
            response.status_code,
            body["error"].get("code", "ERROR"),
            body["error"].get("message", "Request failed"),
        )

    detail = body.get("detail")

    if response.status_code == 401:
        return ApiError(401, "UNAUTHORISED", detail or "Please log in again")

    if response.status_code == 422:
        return ApiError(422, "INVALID_REQUEST", "Invalid input")

    return ApiError(
        response.status_code, "ERROR",
        detail if isinstance(detail, str) else "Request failed"
    )
