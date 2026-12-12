from sqlalchemy import text

from database.connection import engine

from rag.document_loader import load_documents

from rag.chunker import chunk_documents

from rag.embeddings import generate_embeddings


def ingest_documents():

    documents = load_documents()

    if not documents:

        raise ValueError("No documents found")

    chunks = chunk_documents(documents)

    if not chunks:

        raise ValueError("No document chunks found")

    contents = [

        chunk.page_content

        for chunk in chunks

    ]

    embeddings = generate_embeddings(contents)

    if len(chunks) != len(embeddings):

        raise ValueError("Embedding count mismatch")

    records = []

    for chunk, embedding in zip(
        chunks,
        embeddings
    ):

        records.append({

            "document_name":
                chunk.metadata["source"],

            "document_type":
                chunk.metadata["document_type"],

            "content":
                chunk.page_content,

            "chunk_index":
                chunk.metadata["chunk_index"],

            "embedding":
                str(embedding)

        })

    statement = text(
        """
        INSERT INTO enterprise.documents (

            document_name,
            document_type,
            content,
            chunk_index,
            embedding

        )

        VALUES (

            :document_name,
            :document_type,
            :content,
            :chunk_index,
            CAST(:embedding AS vector)

        )
        """
    )

    with engine.begin() as connection:

        # Replace the local demo knowledge base.
        # The operation is transactional.

        connection.execute(
            text(
                "DELETE FROM enterprise.documents"
            )
        )

        connection.execute(
            statement,
            records
        )

    print("\nDocument ingestion completed")

    print("Documents:", len(documents))

    print("Chunks:", len(chunks))

    print("Embeddings:", len(embeddings))


if __name__ == "__main__":

    ingest_documents()