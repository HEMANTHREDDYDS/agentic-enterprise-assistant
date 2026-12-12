import pytest

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from database.research_connection import (
    research_engine
)

from rag.retriever import retrieve_documents

from rag.pipeline import answer_question

# Needs the local PostgreSQL database or Ollama; skipped in CI.
pytestmark = pytest.mark.integration


def test_documents_available():

    with research_engine.connect() as connection:

        count = connection.execute(

            text(
                """
                SELECT COUNT(DISTINCT document_name)
                FROM enterprise.documents
                """
            )

        ).scalar()

        assert count >= 5


def test_vector_dimensions():

    with research_engine.connect() as connection:

        invalid_count = connection.execute(

            text(
                """
                SELECT COUNT(*)

                FROM enterprise.documents

                WHERE embedding IS NULL

                OR vector_dims(embedding) != 384
                """
            )

        ).scalar()

        assert invalid_count == 0


def test_retention_retrieval():

    documents = retrieve_documents(

        "What is the customer retention discount?",

        top_k=3

    )

    names = [

        document["document_name"]

        for document in documents

    ]

    assert "customer_retention_policy.txt" in names


def test_research_write_blocked():

    with research_engine.connect() as connection:

        with pytest.raises(DBAPIError) as error:

            connection.execute(

                text(
                    """
                    UPDATE enterprise.documents

                    SET content = content

                    WHERE FALSE
                    """
                )

            )

        assert error.value.orig.sqlstate in (
            "25006",
            "42501"
        )


def test_rag_answer():

    result = answer_question(

        "What is the maximum retention discount?"

    )

    assert result["answer"]

    assert "15" in result["answer"]

    assert result["sources"]