from langchain_text_splitters import (
    RecursiveCharacterTextSplitter
)

from rag.document_loader import load_documents


def chunk_documents(documents):

    splitter = RecursiveCharacterTextSplitter(

        chunk_size=500,

        chunk_overlap=80,

        separators=[
            "\n\n",
            "\n",
            ". ",
            " ",
            ""
        ]

    )

    chunks = []

    for document in documents:

        document_chunks = splitter.split_documents(
            [document]
        )

        for index, chunk in enumerate(
            document_chunks
        ):

            chunk.metadata["chunk_index"] = index

            chunks.append(chunk)

    return chunks


if __name__ == "__main__":

    documents = load_documents()

    chunks = chunk_documents(documents)

    print("\nTotal documents:", len(documents))

    print("Total chunks:", len(chunks))

    for chunk in chunks:

        print("\nMetadata:", chunk.metadata)

        print("Characters:", len(chunk.page_content))

        print("Content:", chunk.page_content[:100])