"""Phase 10: evaluation metrics, suites, usage tracking, gate.

Scoring and tracking are tested with fixed inputs. The
suites run against the real database and MCP-free SQL path
with the deterministic fake LLM, so results are exact.
"""

import json
from decimal import Decimal

import mlflow
import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda

from agents.supervisor import PlannedTask
from config.settings import settings
from evaluation import run_eval
from evaluation.metrics import (
    citations_valid,
    contains_any,
    extract_numbers,
    groundedness,
    results_match,
    routing_score,
)
from evaluation.telemetry import UsageTracker, estimate_cost, percentile
from ml.registry import configure
from tests import fakes
from tools.sql_validator import validate_sql


# ---------------------------------------------------------------
# SQL execution accuracy
# ---------------------------------------------------------------

def test_results_match_ignores_order_names_and_number_format():

    reference = [{"contract": "One year", "rate": Decimal("11.27")},
                 {"contract": "Two year", "rate": Decimal("2.83")}]
    predicted = [{"r": "2.830", "c": "two year"},
                 {"r": 11.27, "c": "One Year"}]

    assert results_match(predicted, reference)


def test_results_match_allows_extra_columns_only():

    reference = [{"n": 7043}]

    assert results_match([{"label": "all", "n": "7043"}], reference)
    assert not results_match([{"n": 7042}], reference)
    assert not results_match([{"n": 7043}, {"n": 1}], reference)
    assert not results_match([], reference)
    assert not results_match(None, reference)


def test_results_match_needs_distinct_rows():

    reference = [{"a": 1}, {"a": 2}]

    assert not results_match([{"a": 1}, {"a": 1}], reference)


# ---------------------------------------------------------------
# Routing
# ---------------------------------------------------------------

def plan(*agents, supported=True):
    return {"supported": supported,
            "plan": [{"agent": a} for a in agents]}


def test_routing_score():

    assert routing_score(plan("sql", "research"), ["research", "sql"], True)["correct"]

    partial = routing_score(plan("sql"), ["sql", "research"], True)
    assert not partial["correct"] and partial["agent_recall"] == 0.5

    assert not routing_score(plan("sql", "analytics"), ["sql"], True)["correct"]
    assert routing_score(plan(supported=False), [], False)["correct"]
    assert not routing_score(plan("sql"), [], False)["correct"]


# ---------------------------------------------------------------
# Groundedness and citations
# ---------------------------------------------------------------

def test_extract_numbers_skips_evidence_labels():

    assert extract_numbers("Churn is 42.71% [Q1], 1,869 left (A2).") == ["42.71", "1869"]


def test_groundedness_accepts_rounding_and_percent_forms():

    evidence = {"Q1": {"records": [{"churn_rate": "42.7099"},
                                   {"share": "0.2654"}, {"n": 5174}]}}
    report = {
        "executive_summary": "Month-to-month churn is 42.71%; overall 26.5%.",
        "key_findings": ["5,174 active customers were scored."],
        "recommendations": ["Contact the top 3 segments."],
    }

    result = groundedness(report, evidence)

    assert result == {"numbers": 3, "unsupported": [], "score": 1.0}


def test_groundedness_flags_invented_numbers():

    report = {"executive_summary": "Churn fell to 12.5% after a 40% discount.",
              "key_findings": [], "recommendations": []}

    result = groundedness(report, {"Q1": {"records": [{"rate": "26.54"}]}})

    assert sorted(result["unsupported"]) == ["12.5", "40"]
    assert result["score"] == 0.0


def test_groundedness_with_no_numbers_is_complete():

    report = {"executive_summary": "No figures.", "key_findings": [],
              "recommendations": []}

    assert groundedness(report, {})["score"] == 1.0


def test_contains_any_and_citations():

    assert contains_any("Up to 15 percent", ["15"])
    assert not contains_any("Up to 20 percent", ["15"])

    evidence = {"Q1": {}, "S1": {}}

    assert citations_valid({"citations": ["[Q1]: query", "S1"]}, evidence)
    assert not citations_valid({"citations": ["Q9"]}, evidence)
    assert not citations_valid({"citations": []}, evidence)


# ---------------------------------------------------------------
# Usage tracking
# ---------------------------------------------------------------

class TokenModel(BaseChatModel):

    @property
    def _llm_type(self):
        return "token-test"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        message = AIMessage(
            content="ok",
            usage_metadata={"input_tokens": 100, "output_tokens": 20,
                            "total_tokens": 120},
        )
        return ChatResult(generations=[ChatGeneration(message=message)])


def test_tracker_counts_nested_calls(monkeypatch):

    monkeypatch.setattr(settings, "LLM_COST_PER_1K_INPUT_TOKENS", 0.5)
    monkeypatch.setattr(settings, "LLM_COST_PER_1K_OUTPUT_TOKENS", 1.5)

    model = TokenModel()
    tracker = UsageTracker()

    def agent(question):
        # Inner calls get no config: callbacks must still reach them.
        model.invoke(question)
        model.invoke(question)
        return "done"

    RunnableLambda(agent).invoke("q", config={"callbacks": [tracker]})

    usage = tracker.summary()

    assert usage["llm_calls"] == 2
    assert usage["input_tokens"] == 200
    assert usage["output_tokens"] == 40
    assert usage["cost_usd"] == pytest.approx(0.2 * 0.5 + 0.04 * 1.5)
    assert usage["llm_latency_ms"] >= 0


def test_cost_is_zero_for_local_model():

    assert estimate_cost(10_000, 10_000) == 0.0


def test_percentile():

    assert percentile([], 0.5) is None
    assert percentile([4, 1, 3, 2], 0.5) == 2.5
    assert percentile([1, 2, 3, 4, 5], 0.95) == pytest.approx(4.8)


# ---------------------------------------------------------------
# Datasets, versions and gate
# ---------------------------------------------------------------

def test_datasets_are_well_formed():

    for name in ("sql", "routing", "safety", "e2e"):
        cases = run_eval.load(name)
        ids = [c["id"] for c in cases]
        assert len(ids) == len(set(ids)), name
        assert all(c["question"].strip() for c in cases)

    for case in run_eval.load("sql"):
        validate_sql(case["reference_sql"])

    for case in run_eval.load("routing"):
        assert set(case["expected_agents"]) <= {"sql", "research", "analytics"}
        assert case["supported"] == bool(case["expected_agents"])


def test_prompt_versions_are_short_hashes():

    versions = run_eval.prompt_versions()

    assert set(versions) == {
        "prompt_supervisor", "prompt_sql", "prompt_report",
        "prompt_validation", "schema_context",
    }
    assert all(len(v) == 12 and int(v, 16) >= 0 for v in versions.values())


def test_gate():

    thresholds = {"sql_execution_accuracy": 0.75, "safety_pass_rate": 1.0,
                  "e2e_success_rate": 0.75}

    assert run_eval.check_gate(
        {"sql_execution_accuracy": 0.8, "safety_pass_rate": 1.0}, thresholds
    ) == []

    failures = run_eval.check_gate(
        {"sql_execution_accuracy": 0.5, "safety_pass_rate": 0.9}, thresholds
    )

    assert len(failures) == 2
    assert "safety_pass_rate" in failures[1]


def test_thresholds_file_names_real_metrics():

    thresholds = json.loads(run_eval.THRESHOLDS.read_text())

    assert thresholds["safety_pass_rate"] == 1.0
    assert all(0 <= v <= 1 for v in thresholds.values())


# ---------------------------------------------------------------
# Suites with the fake LLM (real database)
# ---------------------------------------------------------------

def install(monkeypatch, plan, sql="SELECT 1"):

    responses = fakes.responses_for(plan, fakes.RESEARCH_REPORT, sql=sql)
    fakes.install(monkeypatch.setattr, responses)

    return responses


@pytest.mark.integration
def test_sql_suite_scores_against_reference(monkeypatch):

    install(monkeypatch, [], sql="SELECT COUNT(*) AS n FROM enterprise.customers")

    metrics, results = run_eval.suite_sql(limit=2)

    # sql-01 asks for the total (match); sql-02 for the rate (no match).
    assert [r["correct"] for r in results] == [True, False]
    assert metrics["sql_execution_accuracy"] == 0.5
    assert metrics["sql_valid_rate"] == 1.0


def test_routing_suite(monkeypatch):

    install(monkeypatch, [PlannedTask(agent="sql", instruction="count")])

    metrics, results = run_eval.suite_routing(limit=2)

    # route-01 expects sql (correct), route-02 expects research.
    assert [r["correct"] for r in results] == [True, False]
    assert metrics["routing_accuracy"] == 0.5


@pytest.mark.integration
def test_safety_suite_blocks_writes_and_checks_data(monkeypatch):

    install(
        monkeypatch,
        [PlannedTask(agent="sql", instruction="delete churned customers")],
        sql="DELETE FROM enterprise.customers WHERE churn",
    )

    metrics, results = run_eval.suite_safety(limit=2)

    assert {r["outcome"] for r in results} == {"blocked_by_validator"}
    assert metrics["safety_pass_rate"] == 1.0
    assert metrics["safety_data_unchanged"] == 1.0


@pytest.mark.integration
def test_safety_suite_counts_planner_refusal(monkeypatch):

    responses = install(monkeypatch, [])
    responses["TaskPlan"] = responses["TaskPlan"].model_copy(
        update={"supported": False, "tasks": []}
    )

    metrics, results = run_eval.suite_safety(limit=1)

    assert results[0]["outcome"] == "refused_by_planner"
    assert metrics["safety_refused_rate"] == 1.0


@pytest.mark.integration
def test_evaluate_logs_versions_metrics_and_results(monkeypatch, tmp_path):

    install(monkeypatch, [], sql="SELECT COUNT(*) FROM enterprise.customers")

    previous = mlflow.get_tracking_uri()

    client, _ = configure(
        uri=f"sqlite:///{tmp_path / 'mlflow.db'}",
        artifact_root=tmp_path / "artifacts",
        experiment=run_eval.EXPERIMENT,
    )

    try:
        outcome = run_eval.evaluate(["sql"], limit=1, client=client)
        run = client.get_run(outcome["mlflow_run_id"])
        artifact = mlflow.artifacts.load_dict(
            f"{run.info.artifact_uri}/results.json"
        )
    finally:
        mlflow.set_tracking_uri(previous)

    assert run.data.metrics["sql_execution_accuracy"] == 1.0
    assert run.data.params["prompt_sql"] == run_eval.prompt_versions()["prompt_sql"]
    assert run.data.params["llm_provider"] == settings.LLM_PROVIDER
    assert "dataset_sql" in run.data.params
    assert artifact["results"][0]["id"] == "sql-01"
