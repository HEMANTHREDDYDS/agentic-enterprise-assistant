from agents.analytics_agent import AnalyticsAgent

from agents.reporting_agent import ReportingAgent

from rag.retriever import retrieve_documents


analytics = AnalyticsAgent().churn_analysis()

documents = retrieve_documents(
    "Customer retention policy and discount approval"
)

evidence = {

    "A1": analytics

}

for index, document in enumerate(
    documents,
    start=1
):

    evidence[f"S{index}"] = {

        "source": document["document_name"],

        "content": document["content"]

    }


report = ReportingAgent().run(

    "Generate a customer churn management report",

    evidence

)

for key, value in report.items():

    print(f"\n{key.upper()}:")

    print(value)