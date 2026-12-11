from config.llm import get_llm


def test_llm_connection():

    llm = get_llm()

    response = llm.invoke(
        "Explain customer churn in two sentences."
    )

    print("\nLLM Response:\n")
    print(response.content)

    assert response.content