from time import perf_counter

from rag.retriever import retrieve_documents


EVALUATION_DATA = [

    {
        "question":
            "What is the maximum retention discount?",

        "expected": [
            "customer_retention_policy.txt"
        ]
    },

    {
        "question":
            "Who approves refunds exceeding 100 pounds?",

        "expected": [
            "refund_policy.txt"
        ]
    },

    {
        "question":
            "What is the response time for high priority tickets?",

        "expected": [
            "support_sla.txt"
        ]
    },

    {
        "question":
            "What happens when customers have three unresolved tickets?",

        "expected": [
            "escalation_policy.txt"
        ]
    },

    {
        "question":
            "Can AI agents modify business data?",

        "expected": [
            "data_privacy_policy.txt"
        ]
    },

    {
        "question":
            "How should we handle high churn risk customers with unresolved support tickets?",

        "expected": [
            "customer_retention_policy.txt",
            "escalation_policy.txt"
        ]
    }

]


def evaluate():

    hits = []

    recalls = []

    reciprocal_ranks = []

    latencies = []

    for item in EVALUATION_DATA:

        start = perf_counter()

        results = retrieve_documents(

            item["question"],

            top_k=3,

            min_similarity=0.25

        )

        elapsed = perf_counter() - start

        retrieved = list(dict.fromkeys(

            result["document_name"]

            for result in results

        ))

        expected = set(item["expected"])

        relevant = expected.intersection(
            retrieved
        )

        hit = int(bool(relevant))

        recall = len(relevant) / len(expected)

        reciprocal_rank = 0

        for rank, document in enumerate(
            retrieved,
            start=1
        ):

            if document in expected:

                reciprocal_rank = 1 / rank

                break

        hits.append(hit)

        recalls.append(recall)

        reciprocal_ranks.append(
            reciprocal_rank
        )

        latencies.append(elapsed)

        print("\nQuestion:", item["question"])

        print("Expected:", item["expected"])

        print("Retrieved:", retrieved)

        print("Hit:", hit)

        print("Recall:", round(recall, 3))

    print("\n========== EVALUATION ==========")

    print(
        "Hit Rate@3:",
        round(sum(hits) / len(hits), 4)
    )

    print(
        "Mean Recall@3:",
        round(sum(recalls) / len(recalls), 4)
    )

    print(
        "MRR:",
        round(
            sum(reciprocal_ranks)
            / len(reciprocal_ranks),
            4
        )
    )

    print(
        "Average retrieval latency:",
        round(
            sum(latencies) / len(latencies),
            3
        ),
        "seconds"
    )

    return {
        "hit_rate_at_3": sum(hits) / len(hits),
        "recall_at_3": sum(recalls) / len(recalls),
        "mrr": sum(reciprocal_ranks) / len(reciprocal_ranks),
        "avg_latency_s": sum(latencies) / len(latencies),
        "cases": len(EVALUATION_DATA),
    }


if __name__ == "__main__":

    evaluate()
