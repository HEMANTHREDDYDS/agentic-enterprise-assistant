import pytest
from config.llm import get_llm

# Needs the local PostgreSQL database or Ollama; skipped in CI.
pytestmark = pytest.mark.integration


def test_llm_connection():

    llm = get_llm()

    response = llm.invoke(
        "Explain customer churn in two sentences."
    )

    print("\nLLM Response:\n")
    print(response.content)

    assert response.content