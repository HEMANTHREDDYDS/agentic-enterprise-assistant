from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from workflows.graph import build_graph

from workflows.run_agent import initial_state

from workflows.nodes import (

    dispatcher_node,

    fail_task

)


def test_graph_compilation():

    graph = build_graph()

    assert graph is not None


def sample_task():

    return {

        "task_id": "T1",

        "agent": "analytics",

        "instruction": "Analyse churn",

        "analysis_type": "churn",

        "status": "pending",

        "attempts": 0

    }


def test_dispatcher():

    state = initial_state(
        "Analyse churn"
    )

    state["plan"] = [
        sample_task()
    ]

    result = dispatcher_node(state)

    assert result["current_task"]["agent"] == "analytics"

    assert result["current_task"]["attempts"] == 1


def test_task_retry():

    state = initial_state(
        "Analyse churn"
    )

    task = sample_task()

    task["status"] = "running"

    task["attempts"] = 1

    state["plan"] = [task]

    state["current_task"] = task

    result = fail_task(

        state,

        RuntimeError("Temporary failure")

    )

    assert result["plan"][0]["status"] == "pending"

    assert len(result["errors"]) == 1


def test_task_failure():

    state = initial_state(
        "Analyse churn"
    )

    task = sample_task()

    task["status"] = "running"

    task["attempts"] = 3

    state["plan"] = [task]

    state["current_task"] = task

    result = fail_task(

        state,

        RuntimeError("Permanent failure")

    )

    assert result["plan"][0]["status"] == "failed"


def test_unsupported_request(monkeypatch):

    monkeypatch.setattr(

        "workflows.nodes.SupervisorAgent.run",

        lambda self, question, context="": {

            "supported": False,

            "reason": "Database writes are unsupported",

            "plan": []

        }

    )

    graph = build_graph()

    result = graph.invoke(

        initial_state(
            "Delete all customers"
        )

    )

    assert result["status"] == "unsupported"

    assert result["files"] == {}


def test_end_to_end_mocked(monkeypatch):

    monkeypatch.setattr(

        "workflows.nodes.SupervisorAgent.run",

        lambda self, question, context="": {

            "supported": True,

            "reason": "Churn analysis required",

            "plan": [sample_task()]

        }

    )

    monkeypatch.setattr(

        "workflows.nodes.AnalyticsAgent.run",

        lambda self, analysis_type: {

            "analysis_type": "churn",

            "overall_churn_rate": 26.54

        }

    )

    monkeypatch.setattr(

        "workflows.nodes.generate_chart",

        lambda analysis, suffix=None: "mock_chart.png"

    )

    monkeypatch.setattr(

        "workflows.nodes.ReportingAgent.run",

        lambda self, question, evidence: {

            "executive_summary":
                "Churn rate is 26.54% [A1]."

        }

    )

    monkeypatch.setattr(

        "workflows.nodes.ValidationAgent.run",

        lambda self, report, evidence: {

            "approved": True

        }

    )

    monkeypatch.setattr(

        "workflows.nodes.generate_report_files",

        lambda **kwargs: {

            "pdf_path": "mock_report.pdf"

        }

    )

    # Phase 7: approval needs a checkpointer and an
    # explicit reviewer decision before export.
    graph = build_graph(checkpointer=InMemorySaver())

    config = {
        "configurable": {"thread_id": "test-thread"},
        "recursion_limit": 60
    }

    result = graph.invoke(

        initial_state("Analyse churn"),

        config=config

    )

    assert result["status"] == "awaiting_approval"

    assert result["files"] == {}

    pending = result["__interrupt__"][0].value

    result = graph.invoke(

        Command(resume={
            "request_id": pending["request_id"],
            "digest": pending["digest"],
            "decision": "approved",
            "reviewer_id": "test-reviewer"
        }),

        config=config

    )

    assert result["status"] == "completed"

    assert result["plan"][0]["status"] == "completed"

    assert result["validation"]["approved"]

    assert "A1" in result["evidence"]