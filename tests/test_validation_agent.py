from agents.validation_agent import ValidationAgent


def get_evidence():

    return {

        "A1": {

            "analysis_type": "churn",

            "total_customers": 1000,

            "churned_customers": 250,

            "retained_customers": 750,

            "overall_churn_rate": 25.0

        }

    }


def test_correct_metrics():

    evidence = get_evidence()

    issues = ValidationAgent().validate_metrics(
        evidence
    )

    assert issues == []


def test_incorrect_metrics():

    evidence = get_evidence()

    evidence["A1"]["overall_churn_rate"] = 50

    issues = ValidationAgent().validate_metrics(
        evidence
    )

    assert issues


def test_valid_citations():

    report = {

        "executive_summary":
            "Customer churn rate is 25% [A1].",

        "citations": ["A1"]

    }

    issues = ValidationAgent().validate_citations(
        report,
        get_evidence()
    )

    assert issues == []


def test_invalid_citations():

    report = {

        "executive_summary":
            "Customer churn rate is 25% [S99].",

        "citations": ["S99"]

    }

    issues = ValidationAgent().validate_citations(
        report,
        get_evidence()
    )

    assert issues


def test_missing_citations():

    report = {

        "executive_summary":
            "Customer churn rate is 25%.",

        "citations": []

    }

    issues = ValidationAgent().validate_citations(
        report,
        get_evidence()
    )

    assert issues

def test_llm_reviewer_does_not_judge_limitations(monkeypatch):

    # Phase 12: limitations state what the evidence does not
    # cover; the LLM reviewer kept rejecting them as unsupported.
    # The reviewer now sees the claims only.
    from langchain_core.runnables import RunnableLambda

    from agents import validation_agent as module

    seen = []

    def fake_review(prompt_value):
        seen.append(prompt_value.to_string())
        return module.ValidationResult(
            approved=True, unsupported_claims=[], issues=[]
        )

    class FakeLlm:
        def with_structured_output(self, _schema):
            return RunnableLambda(fake_review)

    monkeypatch.setattr(module, "get_llm", lambda: FakeLlm())

    report = {
        "executive_summary": "Customer churn rate is 25% [A1].",
        "key_findings": ["Churn rate is 25% [A1]."],
        "limitations": ["The policy does not specify ticket thresholds."],
        "citations": ["A1"],
    }

    evidence = get_evidence()
    evidence["A1"]["source"] = "churn analytics"

    module.ValidationAgent().run(report, evidence)

    assert len(seen) == 1
    assert "Customer churn rate is 25%" in seen[0]
    assert "ticket thresholds" not in seen[0]
