import pytest
from agents.analytics_agent import AnalyticsAgent

# Needs the local PostgreSQL database or Ollama; skipped in CI.
pytestmark = pytest.mark.integration


def test_churn_analysis():

    result = AnalyticsAgent().churn_analysis()

    assert result["total_customers"] > 0

    assert (
        result["churned_customers"]
        + result["retained_customers"]
        == result["total_customers"]
    )

    assert 0 <= result["overall_churn_rate"] <= 100


def test_revenue_analysis():

    result = AnalyticsAgent().revenue_analysis()

    assert result["total_revenue"] >= 0

    assert result["monthly_breakdown"]


def test_support_analysis():

    result = AnalyticsAgent().support_analysis()

    assert (
        result["resolved_tickets"]
        + result["unresolved_tickets"]
        == result["total_tickets"]
    )

    assert 0 <= result["resolution_rate"] <= 100


def test_escalation_analysis():

    result = AnalyticsAgent().escalation_analysis()

    assert result["customers_requiring_review"] >= 0

    for customer in result["customer_preview"]:

        assert customer["unresolved_tickets"] >= 3