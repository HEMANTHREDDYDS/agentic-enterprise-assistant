"""Phase 9: Streamlit interface and its API client.

The app is run with Streamlit's AppTest against a fake API
client, so these tests check what the interface shows and
what it sends, not the API (see test_api.py for that).
"""

from pathlib import Path

import pytest
import requests
from streamlit.testing.v1 import AppTest

from frontend import api_client
from frontend.api_client import ApiClient, ApiError, Session


APP = str(Path(__file__).resolve().parents[1] / "frontend" / "app.py")

THREAD = "11111111-1111-1111-1111-111111111111"

PENDING = {
    "type": "report_approval",
    "thread_id": THREAD,
    "request_id": "22222222-2222-2222-2222-222222222222",
    "digest": "a" * 64,
    "question": "Churn risk by contract?",
    "report": {
        "title": "Churn risk",
        "executive_summary": "274 active customers are high risk [Q1].",
        "key_findings": ["All are Month-to-month [Q1]."],
        "recommendations": ["Offer retention reviews."],
        "limitations": ["Model estimates, not observed churn."],
        "citations": ["Q1"],
    },
    "evidence_ids": ["Q1"],
}


class FakeApi:

    calls: list = []
    pending_value = PENDING
    login_error = None

    def __init__(self, *args, **kwargs):
        pass

    def login(self, user_id, password):
        FakeApi.calls.append(("login", user_id))
        if FakeApi.login_error:
            raise FakeApi.login_error
        return Session("token-1", user_id, "analyst")

    def threads(self, token):
        return [{"thread_id": THREAD, "title": "Churn",
                 "updated_at": "2026-12-12T10:00:00"}]

    def messages(self, token, thread_id):
        return [{"role": "user", "content": "Churn risk by contract?"},
                {"role": "assistant", "content": "Draft report awaiting approval."}]

    def pending(self, token, thread_id):
        return FakeApi.pending_value

    def approvals(self, token):
        return []

    def exports(self, token, thread_id):
        return []

    def memories(self, token):
        return []

    def decide(self, token, thread_id, pending, decision, reason=""):
        FakeApi.calls.append(
            ("decide", token, thread_id, pending["request_id"],
             pending["digest"], decision)
        )
        FakeApi.pending_value = None
        return {"status": "completed" if decision == "approved" else "rejected"}


@pytest.fixture(autouse=True)
def fake_api(monkeypatch):

    FakeApi.calls = []
    FakeApi.pending_value = PENDING
    FakeApi.login_error = None

    monkeypatch.setattr(api_client, "ApiClient", FakeApi)


def logged_in():

    app = AppTest.from_file(APP, default_timeout=30)
    app.session_state["session"] = Session("token-1", "alice", "analyst")
    app.session_state["thread_id"] = THREAD

    return app.run()


def test_login_page_shown_without_session():

    app = AppTest.from_file(APP, default_timeout=30).run()

    assert not app.exception
    assert [t.label for t in app.text_input] == ["User id", "Password"]


def test_login_error_is_shown():

    FakeApi.login_error = ApiError(401, "UNAUTHORISED",
                                   "Invalid user id or password")

    app = AppTest.from_file(APP, default_timeout=30).run()
    app.text_input[0].input("alice")
    app.text_input[1].input("wrong")
    app.button[0].click().run()

    assert app.error[0].value == "Invalid user id or password"
    assert "session" not in app.session_state


def test_pending_report_rendered_and_chat_blocked():

    app = logged_in()

    assert not app.exception

    text = " ".join(m.value for m in app.markdown)

    assert "274 active customers are high risk" in text
    assert "Draft report awaiting approval" in text
    assert app.chat_input[0].disabled is True


def test_approve_sends_the_displayed_request_and_digest():

    app = logged_in()

    approve = next(b for b in app.button if b.label == "Approve and export")
    approve.click().run()

    decisions = [c for c in FakeApi.calls if c[0] == "decide"]

    assert decisions == [(
        "decide", "token-1", THREAD,
        PENDING["request_id"], PENDING["digest"], "approved",
    )]


def test_no_decision_buttons_when_user_cannot_decide():

    FakeApi.pending_value = {**PENDING, "can_decide": False}

    app = logged_in()

    assert not app.exception
    assert not [b for b in app.button
                if b.label in ("Approve and export", "Reject")]
    assert any("Waiting for an approver" in i.value for i in app.info)


# ---------------------------------------------------------------
# API client
# ---------------------------------------------------------------

class Recorder:

    def __init__(self, status=200, body=b"{}", error=None):
        self.status, self.body, self.error = status, body, error
        self.sent = []

    def request(self, method, url, headers=None, timeout=None, **kwargs):

        self.sent.append((method, url, headers, kwargs))

        if self.error:
            raise self.error

        response = requests.Response()
        response.status_code = self.status
        response._content = self.body
        return response


def test_client_sends_bearer_token_and_decision_fields_only():

    http = Recorder(body=b'{"status": "completed"}')
    client = ApiClient("http://api.test", http=http)

    client.decide("tok", THREAD, PENDING, "approved", "ok")

    method, url, headers, kwargs = http.sent[0]

    assert method == "POST"
    assert url == f"http://api.test/threads/{THREAD}/approval"
    assert headers == {"Authorization": "Bearer tok"}
    assert set(kwargs["json"]) == {"request_id", "digest", "decision", "reason"}


@pytest.mark.parametrize("status,body,code", [
    (404, b'{"error": {"code": "NOT_FOUND", "message": "Not found"}}', "NOT_FOUND"),
    (409, b'{"error": {"code": "STALE_APPROVAL", "message": "x"}}', "STALE_APPROVAL"),
    (401, b'{"detail": "Invalid or expired token"}', "UNAUTHORISED"),
    (422, b'{"detail": [{"loc": ["body"]}]}', "INVALID_REQUEST"),
    (502, b"bad gateway", "ERROR"),
])
def test_client_error_mapping(status, body, code):

    client = ApiClient("http://api.test", http=Recorder(status, body))

    with pytest.raises(ApiError) as error:
        client.threads("tok")

    assert error.value.status == status
    assert error.value.code == code


def test_client_reports_unreachable_api():

    client = ApiClient(
        "http://api.test",
        http=Recorder(error=requests.ConnectionError("refused")),
    )

    with pytest.raises(ApiError) as error:
        client.threads("tok")

    assert error.value.code == "API_UNAVAILABLE"
