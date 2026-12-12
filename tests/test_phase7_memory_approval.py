"""Phase 7: persistent memory, human approval and security.

Runs the real graph with the real PostgreSQL checkpointer,
the real MCP server and the isolated enterprise_memory_test
database. Only the LLM is a deterministic fake. The test
database is cleared once per module.
"""

import json
import subprocess
import sys
import threading
from pathlib import Path

import psycopg
import pytest
from langgraph.types import Command
from sqlalchemy import text
from sqlalchemy.engine import make_url

from agents.supervisor import PlannedTask
from config.settings import settings
from mcp_server.client import shutdown_mcp_client
from memory.connection import memory_url
from memory.security import AccessDenied, ApprovalError
from memory.setup import admin_conninfo
from tests import fakes
from workflows.persistent_runner import EnterpriseRunner

# Needs the local PostgreSQL database or Ollama; skipped in CI.
pytestmark = pytest.mark.integration


TEST_DB = settings.MEMORY_TEST_DB_NAME

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def clear_test_database():

    assert TEST_DB.endswith("_test"), "refusing to clear a non-test DB"

    with psycopg.connect(admin_conninfo(TEST_DB), autocommit=True) as c:

        c.execute(
            "TRUNCATE memory.report_exports, memory.approval_decisions, "
            "memory.audit_logs, memory.conversation_messages, "
            "memory.user_memories, memory.conversation_threads, "
            "checkpoints, checkpoint_blobs, checkpoint_writes"
        )


@pytest.fixture(scope="module")
def runner():

    if not settings.MEMORY_DATABASE_URL:
        pytest.skip("MEMORY_DATABASE_URL not configured")

    clear_test_database()

    with EnterpriseRunner(memory_url(TEST_DB)) as test_runner:
        yield test_runner

    shutdown_mcp_client()


@pytest.fixture
def llm(monkeypatch):
    """Research-only plan by default; tests may replace
    the responses dict entries."""

    responses = fakes.responses_for(
        fakes.RESEARCH_PLAN,
        fakes.RESEARCH_REPORT
    )

    prompts = fakes.install(monkeypatch.setattr, responses)

    return responses, prompts


@pytest.fixture
def exported():

    paths = []

    yield paths

    for path in paths:
        Path(path).unlink(missing_ok=True)


def scalar(runner, query, **params):

    with runner.engine.connect() as connection:
        return connection.execute(text(query), params).scalar()


def export_count(runner, thread_id):

    return scalar(
        runner,
        "SELECT count(*) FROM memory.report_exports "
        "WHERE thread_id = CAST(:t AS UUID)",
        t=thread_id
    )


def audit_events(runner, thread_id):

    with runner.engine.connect() as connection:
        return [
            (row.event_type, row.outcome)
            for row in connection.execute(
                text(
                    "SELECT event_type, outcome FROM memory.audit_logs "
                    "WHERE thread_id = CAST(:t AS UUID) ORDER BY audit_id"
                ),
                {"t": thread_id}
            )
        ]


def ask_until_pending(runner, user="alice", question="Retention discount?"):

    thread_id = runner.create_thread(user, "test")

    view = runner.ask(user, thread_id, question)

    assert view["status"] == "awaiting_approval"

    return thread_id, view["pending_approval"]


def decide(runner, reviewer, thread_id, pending, decision="approved", **over):

    return runner.submit_approval(
        reviewer,
        thread_id,
        over.get("request_id", pending["request_id"]),
        over.get("digest", pending["digest"]),
        decision
    )


# Approval flow

def test_no_export_before_approval_then_approve(runner, llm, exported):

    thread_id, pending = ask_until_pending(runner)

    # Nothing exported while pending.
    assert not list(Path("reports").glob(f"report_{pending['request_id']}*"))

    assert export_count(runner, thread_id) == 0

    assert runner.thread_status(thread_id) == "awaiting_approval"

    assert len(pending["digest"]) == 64

    view = decide(runner, "alice", thread_id, pending)

    exported.extend(view["files"].values())

    assert view["status"] == "completed"

    assert all(Path(p).exists() for p in view["files"].values())

    assert pending["request_id"] in view["files"]["pdf_path"]

    assert export_count(runner, thread_id) == 1

    assert runner.thread_status(thread_id) == "idle"

    events = audit_events(runner, thread_id)

    for expected in [
        ("thread_created", "ok"),
        ("approval_requested", "awaiting_approval"),
        ("approval_decision", "approved"),
        ("report_exported", "ok")
    ]:
        assert expected in events


def test_rejection_exports_nothing(runner, llm):

    thread_id, pending = ask_until_pending(runner)

    view = decide(runner, "alice", thread_id, pending, "rejected")

    assert view["status"] == "rejected"

    assert view["files"] == {}

    assert export_count(runner, thread_id) == 0

    assert not list(Path("reports").glob(f"report_{pending['request_id']}*"))


def test_ask_blocked_while_approval_pending(runner, llm):

    thread_id, pending = ask_until_pending(runner)

    with pytest.raises(ApprovalError) as error:
        runner.ask("alice", thread_id, "Another question")

    assert error.value.code == "APPROVAL_PENDING"

    decide(runner, "alice", thread_id, pending, "rejected")


@pytest.mark.parametrize("field", ["digest", "request_id"])
def test_stale_or_tampered_decision_rejected(runner, llm, exported, field):

    thread_id, pending = ask_until_pending(runner)

    wrong = {
        "digest": "0" * 64,
        "request_id": "00000000-0000-0000-0000-000000000000"
    }[field]

    with pytest.raises(ApprovalError) as error:
        decide(runner, "alice", thread_id, pending, **{field: wrong})

    assert error.value.code == "STALE_APPROVAL"

    # Still pending; nothing substituted or exported.
    assert runner.thread_status(thread_id) == "awaiting_approval"

    assert export_count(runner, thread_id) == 0

    assert ("approval_rejected", "stale_or_mismatched") in audit_events(
        runner, thread_id
    )

    view = decide(runner, "alice", thread_id, pending)

    exported.extend(view["files"].values())

    assert view["status"] == "completed"


def test_old_request_rejected_after_new_request(runner, llm, exported):
    """A decision for an earlier report on the same thread
    cannot approve a later one."""

    thread_id, first = ask_until_pending(runner)

    decide(runner, "alice", thread_id, first, "rejected")

    runner.ask("alice", thread_id, "Retention discount again?")

    second = runner.pending_approval("alice", thread_id)

    assert second["request_id"] != first["request_id"]

    with pytest.raises(ApprovalError) as error:
        decide(runner, "alice", thread_id, first)

    assert error.value.code == "STALE_APPROVAL"

    view = decide(runner, "alice", thread_id, second)

    exported.extend(view["files"].values())

    assert view["status"] == "completed"


def test_replayed_decision_rejected(runner, llm, exported):

    thread_id, pending = ask_until_pending(runner)

    view = decide(runner, "alice", thread_id, pending)

    exported.extend(view["files"].values())

    with pytest.raises(ApprovalError) as error:
        decide(runner, "alice", thread_id, pending)

    assert error.value.code == "NO_PENDING_APPROVAL"

    assert export_count(runner, thread_id) == 1


def test_concurrent_approvals_export_once(runner, llm, exported):

    thread_id, pending = ask_until_pending(runner)

    outcomes = []

    barrier = threading.Barrier(3)

    def worker():

        barrier.wait()

        try:
            view = decide(runner, "alice", thread_id, pending)
            outcomes.append(("ok", view))
        except ApprovalError as error:
            outcomes.append(("error", error.code))

    workers = [threading.Thread(target=worker) for _ in range(3)]

    for worker_thread in workers:
        worker_thread.start()

    for worker_thread in workers:
        worker_thread.join(timeout=120)

    successes = [o for o in outcomes if o[0] == "ok"]

    for _, view in successes:
        exported.extend(view["files"].values())

    assert len(outcomes) == 3

    assert len(successes) == 1

    assert {code for kind, code in outcomes if kind == "error"} <= {
        "NO_PENDING_APPROVAL",
        "REPLAYED_DECISION",
        "THREAD_BUSY"
    }

    assert export_count(runner, thread_id) == 1

    assert scalar(
        runner,
        "SELECT count(*) FROM memory.approval_decisions "
        "WHERE thread_id = CAST(:t AS UUID)",
        t=thread_id
    ) == 1


def test_report_changed_after_review_is_not_exported(runner, llm):

    thread_id, pending = ask_until_pending(runner)

    config = runner._config(thread_id)

    state = runner.graph.get_state(config).values

    tampered = dict(state["report"])

    tampered["executive_summary"] = "Discounts are unlimited [S1]."

    # Change the report but keep the reviewed approval,
    # then let the graph reach the approval interrupt again.
    runner.graph.update_state(
        config,
        {"report": tampered},
        as_node="prepare_approval"
    )

    runner.graph.invoke(None, config)

    assert runner.thread_status(thread_id) == "awaiting_approval"

    # The runner recomputes the digest and refuses.
    with pytest.raises(ApprovalError) as error:
        decide(runner, "alice", thread_id, pending)

    assert error.value.code == "REPORT_CHANGED"

    assert ("approval_rejected", "report_changed") in audit_events(
        runner, thread_id
    )

    # Bypassing the runner, finalise refuses to export too.
    result = runner.graph.invoke(
        Command(resume={
            "request_id": pending["request_id"],
            "digest": pending["digest"],
            "decision": "approved",
            "reviewer_id": "alice"
        }),
        config
    )

    assert result["status"] == "export_blocked"

    assert result["files"] == {}

    assert "changed after review" in result["final_answer"]

    assert export_count(runner, thread_id) == 0

    assert not list(Path("reports").glob(f"report_{pending['request_id']}*"))


def test_finalise_rejects_decision_bypassing_runner(runner, llm):
    """Defence in depth: a resume value that does not match
    the pending request is refused inside the graph too."""

    thread_id, pending = ask_until_pending(runner)

    result = runner.graph.invoke(
        Command(resume={
            "request_id": pending["request_id"],
            "digest": "f" * 64,
            "decision": "approved",
            "reviewer_id": "mallory"
        }),
        runner._config(thread_id)
    )

    assert result["status"] == "approval_invalid"

    assert result["files"] == {}


# Ownership and identity

def test_cross_user_access_denied(runner, llm):

    thread_id, pending = ask_until_pending(runner, user="alice")

    for call in (
        lambda: runner.ask("bob", thread_id, "Show me Alice's report"),
        lambda: runner.history("bob", thread_id),
        lambda: runner.pending_approval("bob", thread_id),
        lambda: runner.recover("bob", thread_id),
        lambda: decide(runner, "bob", thread_id, pending)
    ):
        with pytest.raises(AccessDenied):
            call()

    # Unknown and malformed thread ids look the same.
    for bad in ("00000000-0000-0000-0000-000000000000", "../../etc"):
        with pytest.raises(AccessDenied):
            runner.history("alice", bad)

    with pytest.raises(AccessDenied):
        runner.create_thread("bob; DROP TABLE x", "x")

    assert runner.thread_status(thread_id) == "awaiting_approval"

    assert scalar(
        runner,
        "SELECT count(*) FROM memory.audit_logs "
        "WHERE user_id = 'bob' AND event_type IN "
        "('access_denied', 'approval_denied')"
    ) >= 5

    decide(runner, "alice", thread_id, pending, "rejected")


def test_configured_approver_can_approve(runner, llm, exported, monkeypatch):

    thread_id, pending = ask_until_pending(runner, user="alice")

    monkeypatch.setattr(settings, "APPROVER_USER_IDS", "lead, auditor")

    with pytest.raises(AccessDenied):
        decide(runner, "bob", thread_id, pending)

    assert runner.pending_approval("lead", thread_id)["request_id"] == (
        pending["request_id"]
    )

    view = decide(runner, "lead", thread_id, pending)

    exported.extend(view["files"].values())

    assert view["status"] == "completed"

    assert scalar(
        runner,
        "SELECT reviewer_id FROM memory.approval_decisions "
        "WHERE request_id = CAST(:r AS UUID)",
        r=pending["request_id"]
    ) == "lead"


# Multi-turn context, state reset and memory

def test_follow_up_uses_history_and_resets_task_state(runner, llm, exported):

    responses, prompts = llm

    thread_id, first = ask_until_pending(
        runner,
        question="Which contract type has the highest churn?"
    )

    view = decide(runner, "alice", thread_id, first)

    exported.extend(view["files"].values())

    # Second turn: a SQL-only plan.
    responses["TaskPlan"] = responses["TaskPlan"].model_copy(update={
        "tasks": [PlannedTask(
            agent="sql",
            instruction="Customers on month-to-month contracts"
        )]
    })

    responses["SQLResponse"] = responses["SQLResponse"].model_copy(update={
        "sql": (
            "SELECT contract, total_customers "
            "FROM enterprise.v_churn_summary "
            "WHERE contract = 'Month-to-month'"
        )
    })

    responses["ReportContent"] = fakes.make_report(
        "Month-to-month has 3875 customers [Q1].",
        ["Q1"]
    )

    prompts.clear()

    view = runner.ask(
        "alice",
        thread_id,
        "What actions should we take for that segment?"
    )

    supervisor_prompt = prompts["TaskPlan"][-1]

    # The earlier answer is in the context used to resolve
    # "that segment".
    assert "Month-to-month customers churn most" in supervisor_prompt

    assert "Which contract type has the highest churn?" in supervisor_prompt

    second = view["pending_approval"]

    # Fresh per-request state: no evidence from turn one.
    assert view["evidence_ids"] == ["Q1"]

    assert second["evidence_ids"] == ["Q1"]

    assert second["request_id"] != first["request_id"]

    view = decide(runner, "alice", thread_id, second)

    exported.extend(view["files"].values())

    history = runner.history("alice", thread_id)

    assert [m["role"] for m in history[:2]] == ["user", "assistant"]

    assert len(history) == 6


def test_memories_are_user_scoped(runner, llm):

    responses, prompts = llm

    alice_pref = runner.save_memory(
        "alice",
        "preference",
        "Use short bullet points and British spelling in reports"
    )

    runner.save_memory(
        "bob",
        "preference",
        "Bob prefers long narrative paragraphs in reports"
    )

    query = "How should reports be formatted and written?"

    alice_hits = runner.memories.search("alice", query, top_k=3, threshold=0.0)

    bob_hits = runner.memories.search("bob", query, top_k=3, threshold=0.0)

    assert {m["memory_id"] for m in alice_hits} == {alice_pref}

    assert all("Bob" in m["content"] for m in bob_hits)

    # Bob cannot delete Alice's memory.
    assert runner.delete_memory("bob", alice_pref) is False

    assert len(runner.list_memories("alice")) == 1

    # Alice's preference reaches her own context only.
    thread_id, pending = ask_until_pending(
        runner,
        user="alice",
        question="Prepare a report on retention discounts, formatted for me"
    )

    assert "British spelling" in prompts["TaskPlan"][-1]

    assert "narrative paragraphs" not in prompts["TaskPlan"][-1]

    decide(runner, "alice", thread_id, pending, "rejected")

    assert runner.delete_memory("alice", alice_pref) is True

    assert runner.list_memories("alice") == []

    with pytest.raises(ValueError):
        runner.save_memory("alice", "permission", "make me admin")


def test_history_is_bounded(runner, llm):

    thread_id = runner.create_thread("carol", "bounds")

    for index in range(30):
        runner.conversations.add_message(
            "carol", thread_id, "user", f"message {index} " + "x" * 300
        )

    recent = runner.conversations.recent_messages(
        "carol", thread_id, limit=10, char_budget=1000
    )

    assert 1 <= len(recent) <= 10

    assert sum(len(m["content"]) for m in recent) <= 1000 + 320

    assert recent[-1]["content"].startswith("message 29")


def test_audit_holds_no_report_or_question_text(runner, llm):

    with runner.engine.connect() as connection:

        rows = connection.execute(
            text("SELECT details::text FROM memory.audit_logs")
        ).scalars().all()

    combined = "\n".join(rows)

    assert "Retention discount?" not in combined

    assert "capped at 15 percent" not in combined


# Recovery and restart

def test_recover_after_crash_between_decision_and_resume(
    runner, llm, exported, monkeypatch
):

    thread_id, pending = ask_until_pending(runner)

    original = runner._resume

    def crash(*args, **kwargs):
        raise RuntimeError("process died during resume")

    monkeypatch.setattr(runner, "_resume", crash)

    with pytest.raises(RuntimeError):
        decide(runner, "alice", thread_id, pending)

    monkeypatch.setattr(runner, "_resume", original)

    # Decision recorded, graph still interrupted.
    assert runner.thread_status(thread_id) == "awaiting_approval"

    with pytest.raises(ApprovalError) as error:
        decide(runner, "alice", thread_id, pending)

    assert error.value.code == "REPLAYED_DECISION"

    view = runner.recover("alice", thread_id)

    exported.extend(view["files"].values())

    assert view["status"] == "completed"

    assert export_count(runner, thread_id) == 1


class Crash(BaseException):
    """Escapes the nodes' error handling, like a process
    kill would."""


def test_recover_failed_run(runner, llm, monkeypatch):

    def explode(self, question, evidence):
        raise Crash()

    monkeypatch.setattr(
        "workflows.nodes.ReportingAgent.run",
        explode
    )

    thread_id = runner.create_thread("alice", "crash")

    with pytest.raises(Crash):
        runner.ask("alice", thread_id, "Retention discount?")

    assert runner.thread_status(thread_id) == "needs_recovery"

    with pytest.raises(ApprovalError) as error:
        runner.ask("alice", thread_id, "Retry please")

    assert error.value.code == "RECOVERY_NEEDED"

    monkeypatch.undo()

    fakes.install(
        monkeypatch.setattr,
        fakes.responses_for(fakes.RESEARCH_PLAN, fakes.RESEARCH_REPORT)
    )

    view = runner.recover("alice", thread_id)

    assert view["status"] == "awaiting_approval"

    decide(runner, "alice", thread_id, view["pending_approval"], "rejected")

    with pytest.raises(ApprovalError) as error:
        runner.recover("alice", thread_id)

    assert error.value.code == "NOTHING_TO_RECOVER"


def test_resume_after_process_restart(runner, exported):

    def run(*args):

        completed = subprocess.run(
            [sys.executable, "-m", "tests.phase7_process", *args],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=300
        )

        assert completed.returncode == 0, completed.stderr[-2000:]

        return json.loads(completed.stdout.strip().splitlines()[-1])

    first = run("ask", "dana")

    assert first["status"] == "awaiting_approval"

    # This process sees the pending approval saved by the
    # other process.
    assert runner.pending_approval("dana", first["thread_id"])["digest"] == (
        first["digest"]
    )

    second = run(
        "approve",
        "dana",
        first["thread_id"],
        first["request_id"],
        first["digest"]
    )

    exported.extend(second["files"].values())

    assert second["status"] == "completed"

    assert export_count(runner, first["thread_id"]) == 1


# Database privileges of memory_user

def _memory_user_conninfo(database):

    return make_url(settings.MEMORY_DATABASE_URL).set(
        drivername="postgresql",
        database=database
    ).render_as_string(hide_password=False)


@pytest.mark.parametrize(
    "database, query",
    [
        ("enterprise_db", "SELECT 1 FROM enterprise.customers"),
        ("enterprise_db", "SELECT 1 FROM enterprise.documents"),
        (TEST_DB, "UPDATE memory.audit_logs SET outcome = 'x'"),
        (TEST_DB, "DELETE FROM memory.audit_logs"),
        (TEST_DB, "DELETE FROM memory.approval_decisions"),
        (TEST_DB, "UPDATE memory.approval_decisions SET decision = 'approved'"),
        (TEST_DB, "DELETE FROM memory.report_exports"),
        (TEST_DB, "DELETE FROM memory.conversation_threads"),
        (TEST_DB, "CREATE TABLE memory.evil (a int)"),
    ]
)
def test_memory_role_privileges(runner, database, query):

    with psycopg.connect(
        _memory_user_conninfo(database),
        autocommit=True
    ) as connection:

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(query)
