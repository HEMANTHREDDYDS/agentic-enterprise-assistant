from langchain_core.output_parsers import StrOutputParser

from config.llm import get_llm

from rag.prompt import RAG_PROMPT

from rag.retriever import retrieve_documents


NO_CONTEXT_ANSWER = (
    "I could not find enough information in the "
    "enterprise documents to answer this question."
)


def format_context(documents: list[dict]) -> str:

    blocks = []

    for index, document in enumerate(documents, start=1):

        blocks.append(
            f"[S{index}] {document['document_name']} "
            f"(chunk {document['chunk_index']})\n"
            f"{document['content']}"
        )

    return "\n\n".join(blocks)


def build_sources(documents: list[dict]) -> list[dict]:

    return [

        {
            "source_id": f"S{index}",
            "document_name": document["document_name"],
            "chunk_index": document["chunk_index"],
            "similarity": round(document["similarity"], 4)
        }

        for index, document in enumerate(documents, start=1)

    ]


def answer_question(question: str, top_k: int = 5) -> dict:

    documents = retrieve_documents(question, top_k=top_k)

    if not documents:

        return {
            "question": question,
            "answer": NO_CONTEXT_ANSWER,
            "sources": []
        }

    chain = RAG_PROMPT | get_llm() | StrOutputParser()

    answer = chain.invoke(
        {
            "question": question,
            "context": format_context(documents)
        }
    )

    return {
        "question": question,
        "answer": answer.strip(),
        "sources": build_sources(documents)
    }


if __name__ == "__main__":

    result = answer_question(
        "What is the maximum retention discount?"
    )

    print(result["answer"])

    print("\nSources:")

    for source in result["sources"]:

        print(source)
