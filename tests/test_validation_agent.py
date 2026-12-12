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