from rag.pipeline import answer_question


def main():

    print("=" * 50)

    print("ENTERPRISE AI RESEARCH ASSISTANT")

    print("Type exit to close the application")

    print("=" * 50)

    while True:

        try:

            question = input("\nYou: ").strip()

        except (EOFError, KeyboardInterrupt):

            print("\nGoodbye!")

            break

        if question.lower() in [
            "exit",
            "quit"
        ]:

            print("Goodbye!")

            break

        if not question:

            continue

        try:

            result = answer_question(question)

            print("\nAssistant:")

            print(result["answer"])

            if not result["sources"]:

                continue

            print("\nRetrieved sources:")

            for source in result["sources"]:

                print(

                    f"- [{source['source_id']}] "

                    f"{source['document_name']} "

                    f"(Similarity: "

                    f"{source['similarity']})"

                )

        except Exception as error:

            print(
                f"Unable to process request: {error}"
            )


if __name__ == "__main__":

    main()