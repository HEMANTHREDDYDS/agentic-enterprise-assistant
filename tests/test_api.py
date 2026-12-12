"""Phase 9: FastAPI service, authentication and authorisation.

Runs the real API (FastAPI TestClient) over the real graph,
PostgreSQL checkpointer, MCP server and the isolated
enterprise_memory_test database. Only the LLM is a
deterministic fake. Users are created with the admin CLI
functions, as an administrator would.
"""

import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import psycopg
import pytest
from fastapi.testclient import TestClient

from backend import users as user_admin
from backend.auth import ALGORITHM, ISSUER
from backend.main import create_app
from config.settings import settings
from memory.connection import memory_url
from memory.setup import admin_conninfo
from tests import fakes

# Needs the local PostgreSQL database or Ollama; skipped in CI.
pytestmark = pytest.mark.integration


TEST_DB = settings.MEMORY_TEST_DB_NAME

PASSWORD = "correct horse battery staple"

USERS = {
    "alice": "analyst",
    "bob": "analyst",
    "carol": "approver",
}


def admin():

    assert TEST_DB.endswith("_test"), "refusing to use a non-test DB"

    return psycopg.connect(admin_conninfo(TEST_DB), autocommit=True)


def clear_and_seed():

    with admin() as c:

        c.execute(
            "TRUNCATE memory.report_exports, memory.approval_decisions, "
            "memory.audit_logs, memory.conversation_messages, "
            "memory.user_memories, memory.conversation_threads, "
            "memory.app_users, memory.run_metrics, "
            "checkpoints, checkpoint_blobs, checkpoint_writes"
        )

        for user_id, role in USERS.items():
            user_admin.create_user(c, user_id, role, PASSWORD)


@pytest.fixture(scope="module")
def client():

    if not settings.MEMORY_DATABASE_URL:
        pytest.skip("MEMORY_DATABASE_URL not configured")

    clear_and_seed()

    app = create_app(memory_url(TEST_DB))

    with TestClient(app) as test_client:
        yield test_client

    with admin() as c:
        paths = c.execute(
            "SELECT markdown_path, pdf_path FROM memory.report_exports"
        ).fetchall()

    for row in paths:
        for path in row:
            Path(path).unlink(missing_ok=True)


@pytest.fixture(autouse=True)
def llm(monkeypatch):

    responses = fakes.responses_for(
        fakes.RESEARCH_PLAN, fakes.RESEARCH_REPORT
    )

    fakes.install(monkeypatch.setattr, responses)


@pytest.fixture(autouse=True)
def unlock_accounts():

    yield

    with admin() as c:
        c.execute(
            "UPDATE memory.app_users "
            "SET failed_logins = 0, locked_until = NULL"
        )


def login(client, user_id, password=PASSWORD):

    return client.post(
        "/auth/token",
        data={"username": user_id, "password": password},
    )


def auth(client, user_id):

    response = login(client, user_id)

    assert response.status_code == 200, response.text

    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def new_pending(client, user_id="alice"):

    headers = auth(client, user_id)

    thread_id = client.post(
        "/threads", json={"title": "t"}, headers=headers
    ).json()["thread_id"]

    view = client.post(
        f"/threads/{thread_id}/questions",
        json={"question": "What is the maximum retention discount?"},
        headers=headers,
    )

    assert view.status_code == 200, view.text
    assert view.json()["status"] == "awaiting_approval"

    return thread_id, view.json()["pending_approval"], headers


def decision(pending, value="approved", **override):

    return {
        "request_id": override.get("request_id", pending["request_id"]),
        "digest": override.get("digest", pending["digest"]),
        "decision": value,
        **{k: v for k, v in override.items()
           if k not in ("request_id", "digest")},
    }


def audit(user_id, event_type):

    with admin() as c:
        return c.execute(
            "SELECT outcome, details::text FROM memory.audit_logs "
            "WHERE user_id = %s AND event_type = %s ORDER BY audit_id",
            (user_id, event_type),
        ).fetchall()


# ---------------------------------------------------------------
# Public endpoints and headers
# ---------------------------------------------------------------

def test_health_is_public_and_sets_security_headers(client):

    response = client.get("/health")

    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Cache-Control"] == "no-store"


def test_app_refuses_to_start_without_strong_secret(monkeypatch):

    monkeypatch.setattr(settings, "AUTH_JWT_SECRET", "short")

    with pytest.raises(RuntimeError, match="AUTH_JWT_SECRET"):
        create_app(memory_url(TEST_DB))


# ---------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------

@pytest.mark.parametrize("method,path", [
    ("get", "/me"),
    ("get", "/threads"),
    ("post", "/threads"),
    ("get", "/approvals"),
    ("get", "/memories"),
])
def test_protected_endpoints_need_a_token(client, method, path):

    response = getattr(client, method)(path)

    assert response.status_code == 401


def test_login_failure_is_generic_and_audited_without_password(client):

    wrong = login(client, "alice", "not the password")
    unknown = login(client, "mallory", "whatever-password")

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()

    entries = audit("alice", "login")

    assert ("bad_password", "{}") in entries
    assert all("not the password" not in details for _, details in entries)


def test_account_locks_after_repeated_failures(client):

    for _ in range(settings.AUTH_MAX_FAILED_LOGINS):
        assert login(client, "bob", "wrong password!").status_code == 401

    locked = login(client, "bob")

    assert locked.status_code == 401
    assert "locked" in locked.json()["detail"]


def test_token_identity_and_role_come_from_database(client):

    me = client.get("/me", headers=auth(client, "carol"))

    assert me.json() == {"user_id": "carol", "role": "approver"}


def _forged(sub="alice", secret=None, **times):

    now = datetime.now(timezone.utc)

    return jwt.encode(
        {
            "sub": sub,
            "iss": ISSUER,
            "iat": times.get("iat", now),
            "exp": times.get("exp", now + timedelta(minutes=5)),
        },
        secret or settings.AUTH_JWT_SECRET,
        algorithm=ALGORITHM,
    )


@pytest.mark.parametrize("token", [
    "not-a-jwt",
    _forged(secret="x" * 40),
    _forged(exp=datetime.now(timezone.utc) - timedelta(minutes=1)),
    _forged(sub="nobody"),
    jwt.encode({"sub": "alice"}, "x" * 40, algorithm=ALGORITHM),
])
def test_bad_tokens_rejected(client, token):

    response = client.get(
        "/me", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 401


def test_unsigned_token_rejected(client):

    token = jwt.encode(
        {"sub": "carol", "iss": ISSUER, "iat": 0, "exp": 4102444800},
        key=None,
        algorithm="none",
    )

    response = client.get(
        "/me", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 401


def test_disabled_user_token_stops_working(client):

    headers = auth(client, "bob")

    with admin() as c:
        user_admin.set_active(c, "bob", False)

    try:
        assert client.get("/me", headers=headers).status_code == 401
        assert login(client, "bob").status_code == 401
    finally:
        with admin() as c:
            user_admin.set_active(c, "bob", True)


def test_password_change_revokes_older_tokens(client):

    old = _forged(
        sub="bob", iat=datetime.now(timezone.utc) - timedelta(minutes=5)
    )

    with admin() as c:
        user_admin.set_password(c, "bob", PASSWORD)

    response = client.get("/me", headers={"Authorization": f"Bearer {old}"})

    assert response.status_code == 401
    assert client.get("/me", headers=auth(client, "bob")).status_code == 200


def test_app_role_cannot_create_users_or_change_roles(client):

    engine = client.app.state.auth_engine

    from sqlalchemy import text
    from sqlalchemy.exc import ProgrammingError

    for statement in (
        "INSERT INTO memory.app_users (user_id, password_hash, role) "
        "VALUES ('eve', 'x', 'approver')",
        "UPDATE memory.app_users SET role = 'approver'",
        "UPDATE memory.app_users SET password_hash = 'x'",
        "UPDATE memory.app_users SET is_active = TRUE",
        "DELETE FROM memory.app_users",
    ):
        with engine.connect() as connection:
            with pytest.raises(ProgrammingError) as error:
                connection.execute(text(statement))
            assert error.value.orig.sqlstate == "42501"


# ---------------------------------------------------------------
# Threads, approval and exports
# ---------------------------------------------------------------

def test_full_flow_ask_approve_download(client):

    thread_id, pending, headers = new_pending(client)

    assert client.get(
        f"/threads/{thread_id}/exports", headers=headers
    ).json()["exports"] == []

    shown = client.get(f"/threads/{thread_id}/approval", headers=headers)

    assert shown.json()["pending_approval"]["digest"] == pending["digest"]

    done = client.post(
        f"/threads/{thread_id}/approval",
        json=decision(pending),
        headers=headers,
    )

    assert done.status_code == 200, done.text
    assert done.json()["status"] == "completed"

    exports = client.get(
        f"/threads/{thread_id}/exports", headers=headers
    ).json()["exports"]

    assert len(exports) == 1
    assert exports[0]["approved_by"] == "alice"
    assert "pdf_path" not in exports[0]

    base = f"/threads/{thread_id}/exports/{pending['request_id']}"

    pdf = client.get(f"{base}/pdf", headers=headers)
    md = client.get(f"{base}/md", headers=headers)

    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF")
    assert md.status_code == 200
    assert md.headers["content-type"].startswith("text/markdown")

    history = client.get(
        f"/threads/{thread_id}/messages", headers=headers
    ).json()["messages"]

    assert [m["role"] for m in history] == ["user", "assistant", "assistant"]


def test_reviewer_identity_cannot_come_from_body(client):

    thread_id, pending, headers = new_pending(client)

    response = client.post(
        f"/threads/{thread_id}/approval",
        json=decision(pending, reviewer_id="carol"),
        headers=headers,
    )

    assert response.status_code == 422

    still = client.get(f"/threads/{thread_id}/approval", headers=headers)

    assert still.json()["pending_approval"]["request_id"] == pending["request_id"]


def test_other_users_cannot_reach_a_thread(client):

    thread_id, pending, _ = new_pending(client)

    bob = auth(client, "bob")

    for method, path, body in (
        ("get", f"/threads/{thread_id}/messages", None),
        ("get", f"/threads/{thread_id}/approval", None),
        ("post", f"/threads/{thread_id}/approval", decision(pending)),
        ("post", f"/threads/{thread_id}/questions", {"question": "hi"}),
        ("post", f"/threads/{thread_id}/recover", None),
        ("get", f"/threads/{thread_id}/exports", None),
        ("get", f"/threads/{thread_id}/exports/{pending['request_id']}/pdf", None),
    ):
        kwargs = {"headers": bob}
        if body is not None:
            kwargs["json"] = body
        response = getattr(client, method)(path, **kwargs)
        assert response.status_code == 404, (method, path, response.text)
        assert response.json() == {
            "error": {"code": "NOT_FOUND", "message": "Not found"}
        }

    bob_threads = client.get("/threads", headers=bob).json()["threads"]

    assert thread_id not in {t["thread_id"] for t in bob_threads}

    pending_for_bob = client.get("/approvals", headers=bob).json()["pending"]

    assert thread_id not in {p["thread_id"] for p in pending_for_bob}


def test_approver_sees_and_decides_other_users_reports(client):

    thread_id, pending, _ = new_pending(client)

    carol = auth(client, "carol")

    queue = client.get("/approvals", headers=carol).json()["pending"]

    assert {
        "thread_id": thread_id,
        "owner_id": "alice",
        "request_id": pending["request_id"],
    }.items() <= next(
        p for p in queue if p["thread_id"] == thread_id
    ).items()

    done = client.post(
        f"/threads/{thread_id}/approval",
        json=decision(pending, "rejected", reason="needs more data"),
        headers=carol,
    )

    assert done.status_code == 200
    assert done.json()["status"] == "rejected"

    with admin() as c:
        reviewer = c.execute(
            "SELECT reviewer_id FROM memory.approval_decisions "
            "WHERE request_id = %s",
            (pending["request_id"],),
        ).fetchone()[0]

    assert reviewer == "carol"

    queue = client.get("/approvals", headers=carol).json()["pending"]

    assert thread_id not in {p["thread_id"] for p in queue}


def test_independent_approval_blocks_self_approval(client, monkeypatch):

    monkeypatch.setattr(settings, "AUTH_REQUIRE_INDEPENDENT_APPROVAL", True)

    thread_id, pending, alice = new_pending(client)

    own = client.post(
        f"/threads/{thread_id}/approval",
        json=decision(pending),
        headers=alice,
    )

    assert own.status_code == 404

    other = client.post(
        f"/threads/{thread_id}/approval",
        json=decision(pending),
        headers=auth(client, "carol"),
    )

    assert other.status_code == 200
    assert other.json()["status"] == "completed"


def test_independent_approval_owner_can_view_but_not_decide(
    client, monkeypatch
):

    monkeypatch.setattr(settings, "AUTH_REQUIRE_INDEPENDENT_APPROVAL", True)

    thread_id, pending, alice = new_pending(client)
    carol = auth(client, "carol")

    owner_view = client.get(f"/threads/{thread_id}/approval", headers=alice)

    assert owner_view.status_code == 200
    assert owner_view.json()["pending_approval"]["request_id"] == \
        pending["request_id"]
    assert owner_view.json()["can_decide"] is False

    approver_view = client.get(
        f"/threads/{thread_id}/approval", headers=carol
    )

    assert approver_view.json()["can_decide"] is True

    # Another analyst still cannot see the thread at all.
    bob_view = client.get(
        f"/threads/{thread_id}/approval", headers=auth(client, "bob")
    )

    assert bob_view.status_code == 404

    assert client.post(
        f"/threads/{thread_id}/approval",
        json=decision(pending),
        headers=alice,
    ).status_code == 404

    assert client.post(
        f"/threads/{thread_id}/approval",
        json=decision(pending),
        headers=carol,
    ).json()["status"] == "completed"

    exports = client.get(f"/threads/{thread_id}/exports", headers=alice)

    assert exports.status_code == 200
    assert len(exports.json()["exports"]) == 1
    assert exports.json()["exports"][0]["approved_by"] == "carol"


def test_stale_and_replayed_decisions_rejected(client):

    thread_id, pending, headers = new_pending(client)

    stale = client.post(
        f"/threads/{thread_id}/approval",
        json=decision(pending, digest="0" * 64),
        headers=headers,
    )

    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "STALE_APPROVAL"

    blocked = client.post(
        f"/threads/{thread_id}/questions",
        json={"question": "another question"},
        headers=headers,
    )

    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "APPROVAL_PENDING"

    first = client.post(
        f"/threads/{thread_id}/approval",
        json=decision(pending),
        headers=headers,
    )

    replay = client.post(
        f"/threads/{thread_id}/approval",
        json=decision(pending),
        headers=headers,
    )

    assert first.status_code == 200
    assert replay.status_code == 409


def test_concurrent_approvals_export_once(client):

    thread_id, pending, headers = new_pending(client)

    results = []

    def submit():
        results.append(client.post(
            f"/threads/{thread_id}/approval",
            json=decision(pending),
            headers=headers,
        ).status_code)

    workers = [threading.Thread(target=submit) for _ in range(3)]

    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    assert sorted(results) == [200, 409, 409]

    with admin() as c:
        count = c.execute(
            "SELECT count(*) FROM memory.report_exports "
            "WHERE request_id = %s",
            (pending["request_id"],),
        ).fetchone()[0]

    assert count == 1


# ---------------------------------------------------------------
# Input limits and memories
# ---------------------------------------------------------------

def test_input_limits(client):

    headers = auth(client, "alice")

    thread_id = client.post(
        "/threads", json={}, headers=headers
    ).json()["thread_id"]

    too_long = client.post(
        f"/threads/{thread_id}/questions",
        json={"question": "x" * 5000},
        headers=headers,
    )

    assert too_long.status_code == 422

    huge = client.post(
        f"/threads/{thread_id}/questions",
        content=b'{"question": "' + b"x" * 70000 + b'"}',
        headers={**headers, "Content-Type": "application/json"},
    )

    assert huge.status_code == 413

    bad_id = client.get("/threads/not-a-uuid/messages", headers=headers)

    assert bad_id.status_code == 404


def test_memories_are_private(client):

    alice = auth(client, "alice")
    bob = auth(client, "bob")

    memory_id = client.post(
        "/memories",
        json={"kind": "preference", "content": "Use bullet points"},
        headers=alice,
    ).json()["memory_id"]

    bob_ids = {
        m["memory_id"]
        for m in client.get("/memories", headers=bob).json()["memories"]
    }

    assert memory_id not in bob_ids

    assert client.delete(
        f"/memories/{memory_id}", headers=bob
    ).status_code == 404

    assert client.delete(
        f"/memories/{memory_id}", headers=alice
    ).status_code == 204


def test_user_id_is_case_insensitive_at_login(client):

    # Phones and browsers often capitalise the first letter.
    response = login(client, "  Alice ")

    assert response.status_code == 200
    assert response.json()["user_id"] == "alice"


def test_users_are_stored_in_lower_case():

    with admin() as c:
        user_admin.create_user(c, "Dave.Smith", "analyst", PASSWORD)
        stored = c.execute(
            "SELECT user_id FROM memory.app_users WHERE user_id = 'dave.smith'"
        ).fetchone()
        c.execute("DELETE FROM memory.app_users WHERE user_id = 'dave.smith'")

    assert stored == ("dave.smith",)


# ---------------------------------------------------------------
# Phase 10: run metrics
# ---------------------------------------------------------------

def test_ops_metrics_for_approvers_only(client):

    new_pending(client)

    analyst = client.get("/ops/metrics", headers=auth(client, "alice"))

    assert analyst.status_code == 403

    summary = client.get(
        "/ops/metrics?days=1", headers=auth(client, "carol")
    )

    assert summary.status_code == 200

    body = summary.json()

    assert body["runs"] >= 1
    assert 0 <= body["success_rate"] <= 1
    assert body["latency_p50_ms"] is not None
    assert {"kind": "ask", "status": "awaiting_approval"}.items() <= next(
        row for row in body["by_status"] if row["kind"] == "ask"
    ).items()

    bad = client.get("/ops/metrics?days=0", headers=auth(client, "carol"))

    assert bad.status_code == 400


def test_metrics_recorded_for_every_run_kind_without_text(client):

    thread_id, pending, headers = new_pending(client)

    client.post(
        f"/threads/{thread_id}/approval",
        json=decision(pending), headers=headers,
    )

    with admin() as c:
        rows = c.execute(
            "SELECT kind, status, user_id FROM memory.run_metrics "
            "WHERE thread_id = %s ORDER BY metric_id",
            (thread_id,),
        ).fetchall()
        columns = [r[0] for r in c.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'memory' AND table_name = 'run_metrics'"
        )]

    assert rows == [("ask", "awaiting_approval", "alice"),
                    ("resume", "completed", "alice")]
    assert not {"question", "report", "content"} & set(columns)


def test_failed_run_is_still_recorded(client, monkeypatch):

    headers = auth(client, "alice")
    thread_id = client.post(
        "/threads", json={}, headers=headers
    ).json()["thread_id"]

    runner = client.app.state.runner

    def broken(*args, **kwargs):
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(runner.graph, "invoke", broken)

    with pytest.raises(RuntimeError):
        client.post(
            f"/threads/{thread_id}/questions",
            json={"question": "anything"}, headers=headers,
        )

    with admin() as c:
        status = c.execute(
            "SELECT status FROM memory.run_metrics WHERE thread_id = %s",
            (thread_id,),
        ).fetchone()

    assert status == ("error",)
