from sqlalchemy import text

from database.research_connection import (
    research_engine
)

from rag.embeddings import (
    EMBEDDING_DIMENSION,
    generate_embedding
)


def retrieve_documents(

    query: str,

    top_k: int = 5,

    min_similarity: float = 0.25,

    document_types: list[str] | None = None

):

    if not query.strip():

        raise ValueError("Query cannot be empty")

    if not 1 <= top_k <= 20:

        raise ValueError(
            "top_k must be between 1 and 20"
        )

    query_embedding = generate_embedding(query)

    if len(query_embedding) != EMBEDDING_DIMENSION:

        raise ValueError(
            "Unexpected embedding dimension: "
            f"{len(query_embedding)}"
        )

    # Filters are applied in WHERE, before ranking,
    # and bound as parameters.
    type_filter = ""

    parameters = {}

    if document_types:

        type_filter = (
            "AND document_type = ANY(:document_types)"
        )

        parameters["document_types"] = list(
            document_types
        )

    statement = text(
        f"""
        SELECT

            document_id,

            document_name,

            document_type,

            content,

            chunk_index,

            1 - (
                embedding <=>
                CAST(:query_embedding AS vector)
            ) AS similarity

        FROM enterprise.documents

        WHERE embedding IS NOT NULL

        {type_filter}

        ORDER BY

            embedding <=>
            CAST(:query_embedding AS vector)

        LIMIT :top_k
        """
    )

    with research_engine.connect() as connection:

        result = connection.execute(

            statement,

            {

                "query_embedding":
                    str(query_embedding),

                "top_k":
                    top_k,

                **parameters

            }

        )

        rows = result.mappings().all()

    documents = []

    for row in rows:

        document = dict(row)

        document["similarity"] = float(
            document["similarity"]
        )

        if document["similarity"] >= min_similarity:

            documents.append(document)

    return documents


if __name__ == "__main__":

    query = (
        "What should we do with customers "
        "who are likely to churn?"
    )

    documents = retrieve_documents(query)

    for document in documents:

        print("\nSource:", document["document_name"])

        print(
            "Similarity:",
            round(document["similarity"], 4)
        )

        print("Content:", document["content"])