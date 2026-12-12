"""Deterministic LLM double for workflow tests.

Returns a fixed structured response per output schema and
records the prompts it received, so tests can check what
context an agent was given.
"""

from langchain_core.runnables import RunnableLambda

from agents.reporting_agent import ReportContent
from agents.sql_agent import SQLResponse
from agents.supervisor import PlannedTask, TaskPlan
from agents.validation_agent import ValidationResult


AGENT_MODULES = (
    "agents.supervisor",
    "agents.sql_agent",
    "agents.reporting_agent",
    "agents.validation_agent"
)


class FakeLLM:

    def __init__(self, responses: dict, prompts: dict):

        self.responses = responses

        self.prompts = prompts

    def with_structured_output(self, schema):

        name = schema.__name__

        def respond(prompt):

            self.prompts.setdefault(name, []).append(
                prompt.to_string()
            )

            return self.responses[name]

        return RunnableLambda(respond)


def make_report(summary: str, citations: list[str]) -> ReportContent:

    return ReportContent(
        title="Test report",
        executive_summary=summary,
        key_findings=[summary],
        recommendations=[
            "Review with the retention team "
            "(requires human approval)."
        ],
        limitations=["Sales and support data are synthetic."],
        citations=citations
    )


def responses_for(plan: list[PlannedTask], report, sql=None) -> dict:

    return {

        "TaskPlan": TaskPlan(
            supported=True,
            reason="test plan",
            tasks=plan
        ),

        "SQLResponse": SQLResponse(sql=sql or "SELECT 1"),

        "ReportContent": report,

        "ValidationResult": ValidationResult(
            approved=True,
            unsupported_claims=[],
            issues=[]
        )

    }


def install(set_attr, responses: dict) -> dict:
    """Patch get_llm in every agent module. set_attr is
    monkeypatch.setattr or a plain setattr wrapper. Returns
    the dict that collects prompts."""

    prompts: dict = {}

    for module in AGENT_MODULES:
        set_attr(
            f"{module}.get_llm",
            lambda: FakeLLM(responses, prompts)
        )

    return prompts


RESEARCH_PLAN = [
    PlannedTask(
        agent="research",
        instruction="maximum customer retention discount"
    )
]

RESEARCH_REPORT = make_report(
    "Month-to-month customers churn most; retention "
    "discounts are capped at 15 percent [S1].",
    ["S1"]
)
