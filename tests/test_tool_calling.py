import pytest
from langchain_core.tools import tool
from config.llm import get_llm

# Needs the local PostgreSQL database or Ollama; skipped in CI.
pytestmark = pytest.mark.integration


@tool
def calculate_churn_rate(
    total_customers: int,
    churned_customers: int
) -> float:
    """Calculate customer churn rate as a percentage."""

    if total_customers <= 0:
        raise ValueError("Total customers must be positive.")

    if not 0 <= churned_customers <= total_customers:
        raise ValueError("Invalid churned customer count.")

    return round(
        churned_customers / total_customers * 100,
        2
    )


def test_tool_calling():

    llm = get_llm()

    llm_with_tools = llm.bind_tools(
        [calculate_churn_rate]
    )

    response = llm_with_tools.invoke(
        "Use the calculate_churn_rate tool to calculate "
        "the churn rate for 1000 total customers "
        "and 250 churned customers."
    )

    assert response.tool_calls, "No tool call generated"

    for tool_call in response.tool_calls:

        print("Selected tool:", tool_call["name"])
        print("Arguments:", tool_call["args"])

        assert tool_call["name"] == "calculate_churn_rate"

        result = calculate_churn_rate.invoke(
            tool_call["args"]
        )

        print("Tool result:", result)

        assert result == 25.0