"""Long-term, user-scoped memory.

Only explicitly saved items: presentation preferences and
project context. Every query filters by user_id before
ranking, so one user's memories never reach another user.
Memories describe presentation and context only; they never
grant permissions.
"""

from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Engine

from memory.security import parse_uuid, validate_user_id
from rag.embeddings import EMBEDDING_DIMENSION, generate_embedding


KINDS = ("preference", "project_context")

MAX_MEMORY_LENGTH = 2000

MAX_MEMORIES_PER_USER = 200


def _embedding(content: str) -> str:

    vector = generate_embedding(content)

    if len(vector) != EMBEDDING_DIMENSION:
        raise ValueError("Unexpected embedding dimension")

    return str(vector)


class MemoryStore:

    def __init__(self, engine: Engine):

        self.engine = engine

    def save(self, user_id: str, kind: str, content: str) -> str:

        validate_user_id(user_id)

        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")

        content = (content or "").strip()

        if not content or len(content) > MAX_MEMORY_LENGTH:
            raise ValueError(
                f"content must be 1-{MAX_MEMORY_LENGTH} characters"
            )

        if len(self.list_memories(user_id)) >= MAX_MEMORIES_PER_USER:
            raise ValueError("Memory limit reached")

        memory_id = str(uuid4())

        with self.engine.begin() as connection:

            connection.execute(
                text(
                    """
                    INSERT INTO memory.user_memories
                        (memory_id, user_id, kind,
                         content, embedding)
                    VALUES
                        (CAST(:memory_id AS UUID), :user_id,
                         :kind, :content,
                         CAST(:embedding AS vector))
                    """
                ),
                {
                    "memory_id": memory_id,
                    "user_id": user_id,
                    "kind": kind,
                    "content": content,
                    "embedding": _embedding(content)
                }
            )

        return memory_id

    def recent_preferences(self, user_id: str, limit: int = 5) -> list[dict]:
        """Presentation preferences apply to every request,
        whatever its topic, so they are not ranked by
        similarity. Newest first, bounded."""

        validate_user_id(user_id)

        with self.engine.connect() as connection:

            return [

                dict(row)

                for row in connection.execute(
                    text(
                        """
                        SELECT memory_id::text AS memory_id,
                               kind, content
                        FROM memory.user_memories
                        WHERE user_id = :user_id
                          AND kind = 'preference'
                        ORDER BY created_at DESC
                        LIMIT :limit
                        """
                    ),
                    {"user_id": user_id, "limit": limit}
                ).mappings()

            ]

    def list_memories(self, user_id: str) -> list[dict]:

        validate_user_id(user_id)

        with self.engine.connect() as connection:

            return [

                dict(row)

                for row in connection.execute(
                    text(
                        """
                        SELECT memory_id::text AS memory_id,
                               kind, content, created_at
                        FROM memory.user_memories
                        WHERE user_id = :user_id
                        ORDER BY created_at
                        """
                    ),
                    {"user_id": user_id}
                ).mappings()

            ]

    def delete(self, user_id: str, memory_id: str) -> bool:
        """Delete one of the user's own memories. Returns
        False if it does not exist or belongs to someone
        else."""

        validate_user_id(user_id)

        memory_id = parse_uuid(memory_id, "memory_id")

        with self.engine.begin() as connection:

            deleted = connection.execute(
                text(
                    """
                    DELETE FROM memory.user_memories
                    WHERE memory_id = CAST(:memory_id AS UUID)
                      AND user_id = :user_id
                    """
                ),
                {"memory_id": memory_id, "user_id": user_id}
            ).rowcount

        return deleted == 1

    def search(
        self,
        user_id: str,
        query: str,
        top_k: int = 3,
        threshold: float = 0.35,
        kind: str | None = None
    ) -> list[dict]:

        validate_user_id(user_id)

        if kind is not None and kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")

        if not query or not query.strip():
            return []

        if not 1 <= top_k <= 10:
            raise ValueError("top_k must be between 1 and 10")

        with self.engine.connect() as connection:

            rows = connection.execute(
                text(
                    """
                    SELECT memory_id::text AS memory_id,
                           kind, content,
                           1 - (embedding <=>
                                CAST(:embedding AS vector))
                               AS similarity
                    FROM memory.user_memories
                    WHERE user_id = :user_id
                      AND (CAST(:kind AS TEXT) IS NULL
                           OR kind = CAST(:kind AS TEXT))
                    ORDER BY embedding <=>
                             CAST(:embedding AS vector)
                    LIMIT :top_k
                    """
                ),
                {
                    "user_id": user_id,
                    "kind": kind,
                    "embedding": _embedding(query),
                    "top_k": top_k
                }
            ).mappings().all()

        return [

            {**dict(row), "similarity": round(float(row["similarity"]), 4)}

            for row in rows

            if float(row["similarity"]) >= threshold

        ]
