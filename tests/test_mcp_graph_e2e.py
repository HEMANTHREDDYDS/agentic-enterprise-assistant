"""Phase 6 end-to-end tests through the real LangGraph
workflow (workflows.run_agent.run_agent), the real MCP stdio
server and the local database.

Only the LLM is replaced, with a deterministic fake, so plans,
SQL and report text are fixed. Every tool call, deterministic
validation check and report export runs for real. Live-LLM
behaviour is checked separately with the smoke script.
"""

from pathlib import Path

import pytest
from langchain_core.runnables import RunnableLambda

from agents.reporting_agent import ReportContent
from agents.sql_agent import SQLResponse
from agents.supervisor import PlannedTask, TaskPlan
from agents.validation_agent import ValidationResult
from mcp_server.client import MCPClient, shutdown_mcp_client
from workflows import mcp_tools
from workflows.run_agent import resume_agent, run_agent

# Needs the local PostgreSQL database or Ollama; skipped in CI.
pytestmark = pytest.mark.integration


class FakeLLM:
    """Returns a fixed structured response per schema."""

    def __init__(self, responses):
        self.responses = responses

    def with_structured_output(self, schema):

        response = self.responses[schema.__name__]

        return RunnableLambda(lambda _prompt: response)


def install_fake_llm(monkeypatch, plan, report, sql=None):

    responses = {

        "TaskPlan": TaskPlan(
            supported=True,
            reason="test plan",
            tasks=plan
        ),

        "SQLResponse": SQLResponse(
            sql=sql or "SELECT 1"
        ),

        "ReportContent": report,

        "ValidationResult": ValidationResult(
            approved=True,
            unsupported_claims=[],
            issues=[]
        )

    }

    for module in (
        "agents.supervisor",
        "agents.sql_agent",
        "agents.reporting_agent",
        "agents.validation_agent"
    ):
        monkeypatch.setattr(
            f"{module}.get_llm",
            lambda: FakeLLM(responses)
        )


def report(summary, citations):

    return ReportContent(
        title="Test report",
        executive_summary=summary,
        key_findings=[summary],
        recommendations=[
            "Review findings with the retention team "
            "(requires human approval)."
        ],
        limitations=["Sales and support data are synthetic."],
        citations=citations
    )


@pytest.fixture(autouse=True)
def fresh_mcp_client():

    shutdown_mcp_client()

    yield

    shutdown_mcp_client()


@pytest.fixture
def cleanup_reports():

    created = []

    yield created

    for path in created:
        Path(path).unlink(missing_ok=True)


def approve(result, decision="approved"):
    """Phase 7: no export happens before a reviewer decides.
    Check that, then approve the exact reviewed request."""

    assert result["status"] == "awaiting_approval"

    assert result["files"] == {}

    pending = result["pending_approval"]

    return resume_agent(
        result["thread_id"],
        {
            "request_id": pending["request_id"],
            "digest": pending["digest"],
            "decision": decision,
            "reviewer_id": "test-reviewer"
        }
    )


def tools_used(result):

    return [
        (call["task_id"], call["tool"], call["via"], call["status"])
        for call in result["tool_calls"]
    ]


def test_sql_only(monkeypatch, cleanup_reports):

    install_fake_llm(
        monkeypatch,
        plan=[PlannedTask(
            agent="sql",
            instruction="Customers per contract type"
        )],
        sql=(
            "SELECT contract, total_customers "
            "FROM enterprise.v_churn_summary ORDER BY contract"
        ),
        report=report(
            "Month-to-month has 3875 customers [Q1].",
            ["Q1"]
        )
    )

    result = approve(run_agent("How many customers per contract?"))

    cleanup_reports.extend(result["files"].values())

    assert result["status"] == "completed"

    assert tools_used(result) == [
        ("T1", "execute_readonly_sql", "mcp", "ok")
    ]

    q1 = result["evidence"]["Q1"]

    assert {
        row["contract"]: row["total_customers"]
        for row in q1["records"]
    } == {
        "Month-to-month": 3875,
        "One year": 1473,
        "Two year": 1695
    }

    assert q1["provenance"]["via"] == "mcp"

    assert q1["provenance"]["correlation_id"] == (
        result["tool_calls"][0]["correlation_id"]
    )


def test_rag_only(monkeypatch, cleanup_reports):

    install_fake_llm(
        monkeypatch,
        plan=[PlannedTask(
            agent="research",
            instruction="maximum customer retention discount"
        )],
        report=report(
            "Retention discounts are capped at 15 percent [S1].",
            ["S1"]
        )
    )

    result = approve(run_agent("What is the maximum retention discount?"))

    cleanup_reports.extend(result["files"].values())

    assert result["status"] == "completed"

    assert tools_used(result) == [
        ("T1", "search_documents", "mcp", "ok")
    ]

    s1 = result["evidence"]["S1"]

    assert s1["source"] == "customer_retention_policy.txt"

    assert "15" in s1["content"]

    assert isinstance(s1["document_id"], int)

    assert s1["provenance"]["distance_metric"] == "cosine"


def test_hybrid_keeps_provenance_distinct(
    monkeypatch,
    cleanup_reports
):

    install_fake_llm(
        monkeypatch,
        plan=[
            PlannedTask(
                agent="analytics",
                instruction="Churn KPIs",
                analysis_type="churn"
            ),
            PlannedTask(
                agent="research",
                instruction="customer retention policy"
            )
        ],
        report=report(
            "Overall churn is 26.54% and month-to-month is "
            "highest at 42.71% [A1]. High-risk customers are "
            "reviewed within 48 hours [S1].",
            ["A1", "S1"]
        )
    )

    result = approve(run_agent("Analyse churn against retention policy"))

    cleanup_reports.extend(result["files"].values())

    assert result["status"] == "completed"

    tools = tools_used(result)

    assert ("T1", "execute_readonly_sql", "mcp", "ok") in tools

    assert ("T2", "search_documents", "mcp", "ok") in tools

    a1 = result["evidence"]["A1"]

    assert a1["overall_churn_rate"] == 26.54

    assert a1["highest_churn_contract"] == "Month-to-month"

    assert a1["provenance"]["tool"] == "execute_readonly_sql"

    assert result["evidence"]["S1"]["provenance"]["tool"] == (
        "search_documents"
    )

    # Reporting: a validated report was exported.
    assert result["validation"]["approved"] is True

    for path in result["files"].values():
        assert Path(path).exists()


def test_validation_blocks_wrong_citation(
    monkeypatch,
    cleanup_reports
):

    install_fake_llm(
        monkeypatch,
        plan=[PlannedTask(
            agent="research",
            instruction="refund approval policy"
        )],
        report=report(
            "Refunds above 100 pounds need approval [S7].",
            ["S7"]
        )
    )

    result = run_agent("Who approves refunds?")

    cleanup_reports.extend(result["files"].values())

    assert result["status"] == "failed"

    assert result["files"] == {}

    assert result["report_attempts"] == 3


def test_mcp_server_unavailable(monkeypatch):

    broken = MCPClient(
        module="mcp_server.does_not_exist",
        max_retries=1,
        backoff_seconds=0,
        timeout_seconds=20
    )

    monkeypatch.setattr(mcp_tools, "get_mcp_client", lambda: broken)

    install_fake_llm(
        monkeypatch,
        plan=[PlannedTask(
            agent="research",
            instruction="refund approval policy"
        )],
        report=report("unused [S1]", ["S1"])
    )

    try:
        result = run_agent("Who approves refunds?")
    finally:
        broken.close()

    assert result["status"] == "failed"

    assert result["evidence"] == {}

    assert result["files"] == {}

    # Bounded: three task attempts, each with one retry.
    assert len(result["errors"]) == 3

    assert {e["code"] for e in result["errors"]} == {
        "MCP_UNAVAILABLE"
    }

    assert "could not complete" in result["final_answer"]


def test_database_unavailable(monkeypatch):

    broken = MCPClient(
        env={
            "AGENT_DATABASE_URL":
                "postgresql+psycopg://nobody:x@127.0.0.1:1/none"
        },
        max_retries=1,
        backoff_seconds=0
    )

    monkeypatch.setattr(mcp_tools, "get_mcp_client", lambda: broken)

    install_fake_llm(
        monkeypatch,
        plan=[PlannedTask(
            agent="analytics",
            instruction="Churn KPIs",
            analysis_type="churn"
        )],
        report=report("unused [A1]", ["A1"])
    )

    try:
        result = run_agent("Analyse churn")
    finally:
        broken.close()

    assert result["status"] == "failed"

    assert result["evidence"] == {}

    error = result["errors"][0]

    assert error["code"] == "DB_UNAVAILABLE"

    assert error["correlation_id"]

    assert result["tool_calls"][0]["attempts"] == 2


def test_graph_still_works_without_mcp(monkeypatch, cleanup_reports):
    """MCP_ENABLED=false keeps the Phase 5 direct path."""

    monkeypatch.setattr(
        mcp_tools.settings,
        "MCP_ENABLED",
        False
    )

    monkeypatch.setattr(
        mcp_tools,
        "get_mcp_client",
        lambda: pytest.fail("MCP used while disabled")
    )

    install_fake_llm(
        monkeypatch,
        plan=[PlannedTask(
            agent="research",
            instruction="maximum customer retention discount"
        )],
        report=report(
            "Retention discounts are capped at 15 percent [S1].",
            ["S1"]
        )
    )

    result = approve(run_agent("What is the maximum retention discount?"))

    cleanup_reports.extend(result["files"].values())

    assert result["status"] == "completed"

    assert result["evidence"]["S1"]["provenance"] == {
        "via": "direct"
    }
