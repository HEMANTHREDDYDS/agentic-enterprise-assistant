import numpy as np

from rag.embeddings import generate_embedding


def cosine_similarity(vector1, vector2):

    vector1 = np.array(vector1)

    vector2 = np.array(vector2)

    return float(
        np.dot(vector1, vector2)
        /
        (
            np.linalg.norm(vector1)
            * np.linalg.norm(vector2)
        )
    )


def test_embedding_dimension():

    embedding = generate_embedding(
        "Customer retention policy"
    )

    assert len(embedding) == 384


def test_semantic_similarity():

    query = generate_embedding(
        "How can we prevent customers from leaving?"
    )

    relevant = generate_embedding(
        "Customer churn prevention and retention policy"
    )

    unrelated = generate_embedding(
        "How to cook vegetable biryani"
    )

    relevant_score = cosine_similarity(
        query,
        relevant
    )

    unrelated_score = cosine_similarity(
        query,
        unrelated
    )

    print("Relevant similarity:", relevant_score)

    print("Unrelated similarity:", unrelated_score)

    assert relevant_score > unrelated_score