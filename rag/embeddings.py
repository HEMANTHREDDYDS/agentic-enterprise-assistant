from functools import lru_cache

from sentence_transformers import SentenceTransformer


MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"

EMBEDDING_DIMENSION = 384


@lru_cache(maxsize=1)
def get_embedding_model():

    return SentenceTransformer(MODEL_NAME)


def generate_embedding(text: str):

    if not text.strip():

        raise ValueError("Text cannot be empty")

    model = get_embedding_model()

    embedding = model.encode(
        text,
        normalize_embeddings=True
    )

    return embedding.tolist()


def generate_embeddings(texts: list[str]):

    if not texts:

        return []

    model = get_embedding_model()

    embeddings = model.encode(
        texts,
        batch_size=32,
        normalize_embeddings=True,
        show_progress_bar=True
    )

    return embeddings.tolist()


if __name__ == "__main__":

    embedding = generate_embedding(
        "Customer retention policy"
    )

    print("Embedding dimensions:", len(embedding))

    print("First 10 values:", embedding[:10])