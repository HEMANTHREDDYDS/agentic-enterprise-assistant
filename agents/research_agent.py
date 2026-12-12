from langchain_core.tools import tool

from rag.pipeline import answer_question


class ResearchAgent:

    def run(self, question: str):

        return answer_question(question)


@tool
def research_company_policy(question: str) -> dict:
    """
    Search internal enterprise policy documents
    and answer questions about customer retention,
    refunds, support SLAs, escalation and privacy.
    """

    agent = ResearchAgent()

    return agent.run(question)


if __name__ == "__main__":

    agent = ResearchAgent()

    result = agent.run(

        "What is the refund approval policy?"

    )

    print(result["answer"])

    print("\nSources:")

    for source in result["sources"]:

        print(source)