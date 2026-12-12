from pathlib import Path

from pypdf import PdfReader

from langchain_core.documents import Document


DOCUMENT_DIRECTORY = Path("data/documents")


def load_documents(
    directory=DOCUMENT_DIRECTORY
):

    directory = Path(directory)

    if not directory.exists():

        raise FileNotFoundError(directory)

    documents = []

    for file_path in sorted(directory.rglob("*")):

        if not file_path.is_file():

            continue

        extension = file_path.suffix.lower()

        if extension == ".txt":

            content = file_path.read_text(
                encoding="utf-8"
            )

        elif extension == ".pdf":

            reader = PdfReader(file_path)

            content = "\n\n".join(

                page.extract_text() or ""

                for page in reader.pages

            )

        else:

            continue

        if not content.strip():

            print("Skipping empty file:", file_path)

            continue

        document = Document(

            page_content=content,

            metadata={

                "source": file_path.relative_to(
                    directory
                ).as_posix(),

                "document_type": extension[1:]

            }

        )

        documents.append(document)

        print("Loaded:", file_path.name)

    return documents


if __name__ == "__main__":

    documents = load_documents()

    print("Total documents:", len(documents))

    if documents:

        print("\nFirst document:")

        print(documents[0])