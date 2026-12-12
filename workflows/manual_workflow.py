import json

from agents.sql_agent import SQLAgent

from agents.analytics_agent import AnalyticsAgent

from agents.research_agent import ResearchAgent

from agents.reporting_agent import ReportingAgent

from agents.validation_agent import ValidationAgent

from rag.retriever import retrieve_documents

from tools.chart_generator import generate_chart

from tools.report_generator import generate_report_files


def run_workflow():

    question = (
        "Analyse customer churn, identify the "
        "highest churn contract type and recommend "
        "actions based on company retention policy."
    )

    evidence = {}

    print("\nSTEP 1: SQL Agent")

    sql_result = SQLAgent().run(

        "Show customer churn rates by contract type"

    )

    evidence["Q1"] = sql_result

    print("SQL execution completed")


    print("\nSTEP 2: Analytics Agent")

    analytics = AnalyticsAgent().churn_analysis()

    evidence["A1"] = analytics

    chart_path = generate_chart(analytics)

    print("Analytics completed")


    print("\nSTEP 3: Research Agent")

    research_question = (
        "What is the customer retention policy, "
        "review deadline and discount approval rule?"
    )

    research = ResearchAgent().run(
        research_question
    )

    print(research["answer"])

    # Retrieve raw policy evidence for grounding.

    documents = retrieve_documents(
        research_question
    )

    for index, document in enumerate(
        documents,
        start=1
    ):

        evidence[f"S{index}"] = {

            "source": document["document_name"],

            "content": document["content"],

            "chunk_index": document["chunk_index"]

        }

    print("Policy evidence retrieved")


    print("\nSTEP 4: Reporting Agent")

    report = ReportingAgent().run(
        question,
        evidence
    )

    print("Report generated")


    print("\nSTEP 5: Validation Agent")

    validation = ValidationAgent().run(
        report,
        evidence
    )

    print(
        json.dumps(validation, indent=2)
    )


    print("\nSTEP 6: Report Export")

    if not validation["approved"]:

        print(
            "Report rejected. Review validation issues."
        )

        return {

            "status": "validation_failed",

            "report": report,

            "validation": validation

        }

    files = generate_report_files(

        report=report,

        validation=validation,

        evidence=evidence,

        charts=[chart_path]

    )

    print("Report files generated:", files)

    return {

        "status": "completed",

        "report": report,

        "validation": validation,

        "files": files

    }


if __name__ == "__main__":

    result = run_workflow()

    print(
        json.dumps(
            result,
            indent=2,
            default=str
        )
    )