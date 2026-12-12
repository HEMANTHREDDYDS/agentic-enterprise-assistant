"""Conversation threads and short-term message history.

Every read and write checks that the thread belongs to the
calling user.
"""

from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Engine

from memory.security import (
    AccessDenied,
    parse_thread_id,
    validate_user_id
)


MAX_MESSAGE_LENGTH = 20000


class ConversationStore:

    def __init__(self, engine: Engine):

        self.engine = engine

    def create_thread(self, user_id: str, title: str = "") -> str:

        validate_user_id(user_id)

        thread_id = str(uuid4())

        with self.engine.begin() as connection:

            connection.execute(
                text(
                    """
                    INSERT INTO memory.conversation_threads
                        (thread_id, user_id, title)
                    VALUES
                        (CAST(:thread_id AS UUID), :user_id, :title)
                    """
                ),
                {
                    "thread_id": thread_id,
                    "user_id": user_id,
                    "title": (title or "")[:200]
                }
            )

        return thread_id

    def get_owner(self, thread_id: str) -> str | None:

        thread_id = parse_thread_id(thread_id)

        with self.engine.connect() as connection:

            return connection.execute(
                text(
                    """
                    SELECT user_id
                    FROM memory.conversation_threads
                    WHERE thread_id = CAST(:thread_id AS UUID)
                    """
                ),
                {"thread_id": thread_id}
            ).scalar()

    def require_owner(self, user_id: str, thread_id: str) -> str:
        """Return the normalised thread id if user_id owns
        it; otherwise raise AccessDenied."""

        validate_user_id(user_id)

        thread_id = parse_thread_id(thread_id)

        if self.get_owner(thread_id) != user_id:
            raise AccessDenied("Unknown thread")

        return thread_id

    def list_threads(self, user_id: str) -> list[dict]:

        validate_user_id(user_id)

        with self.engine.connect() as connection:

            return [

                dict(row)

                for row in connection.execute(
                    text(
                        """
                        SELECT thread_id::text AS thread_id,
                               title, created_at, updated_at
                        FROM memory.conversation_threads
                        WHERE user_id = :user_id
                        ORDER BY updated_at DESC
                        LIMIT 100
                        """
                    ),
                    {"user_id": user_id}
                ).mappings()

            ]

    def add_message(
        self,
        user_id: str,
        thread_id: str,
        role: str,
        content: str
    ):

        thread_id = self.require_owner(user_id, thread_id)

        if role not in ("user", "assistant"):
            raise ValueError("Invalid message role")

        with self.engine.begin() as connection:

            connection.execute(
                text(
                    """
                    INSERT INTO memory.conversation_messages
                        (thread_id, user_id, role, content)
                    VALUES
                        (CAST(:thread_id AS UUID),
                         :user_id, :role, :content)
                    """
                ),
                {
                    "thread_id": thread_id,
                    "user_id": user_id,
                    "role": role,
                    "content": (content or "")[:MAX_MESSAGE_LENGTH]
                }
            )

            connection.execute(
                text(
                    """
                    UPDATE memory.conversation_threads
                    SET updated_at = now()
                    WHERE thread_id = CAST(:thread_id AS UUID)
                    """
                ),
                {"thread_id": thread_id}
            )

    def recent_messages(
        self,
        user_id: str,
        thread_id: str,
        limit: int = 10,
        char_budget: int = 4000
    ) -> list[dict]:
        """Newest messages that fit both the count limit
        and the character budget, returned oldest first."""

        thread_id = self.require_owner(user_id, thread_id)

        with self.engine.connect() as connection:

            rows = connection.execute(
                text(
                    """
                    SELECT role, content, created_at
                    FROM memory.conversation_messages
                    WHERE thread_id = CAST(:thread_id AS UUID)
                    ORDER BY message_id DESC
                    LIMIT :limit
                    """
                ),
                {"thread_id": thread_id, "limit": limit}
            ).mappings().all()

        selected = []

        used = 0

        for row in rows:

            size = len(row["content"])

            if selected and used + size > char_budget:
                break

            selected.append(dict(row))

            used += size

        return list(reversed(selected))
