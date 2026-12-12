"""Builds the per-request conversation context.

Combines bounded recent history (for resolving follow-ups
such as "that segment") with relevant user memories
(presentation preferences, project context). The text is
labelled as data: agents use it to understand references, not
as instructions, and it never changes permissions.
"""

from config.settings import settings

from memory.conversation import ConversationStore
from memory.persistent_memory import MemoryStore


MAX_LINE = 600


def build_context(
    conversations: ConversationStore,
    memories: MemoryStore,
    user_id: str,
    thread_id: str,
    question: str
) -> dict:

    history = conversations.recent_messages(
        user_id,
        thread_id,
        limit=settings.MEMORY_HISTORY_LIMIT,
        char_budget=settings.MEMORY_HISTORY_CHAR_BUDGET
    )

    # Preferences: always the user's few most recent.
    # Project context: only items similar to the question.
    preferences = memories.recent_preferences(user_id, limit=5)

    project = memories.search(
        user_id,
        question,
        top_k=settings.MEMORY_TOP_K,
        threshold=settings.MEMORY_SIMILARITY_THRESHOLD,
        kind="project_context"
    )

    relevant = preferences + project

    sections = []

    if history:

        lines = [
            f"{message['role'].title()}: "
            f"{message['content'][:MAX_LINE]}"
            for message in history
        ]

        sections.append(
            "Earlier in this conversation (oldest first):\n"
            + "\n".join(lines)
        )

    if preferences:
        sections.append(
            "User presentation preferences (affect wording "
            "and format only):\n"
            + "\n".join(f"- {m['content']}" for m in preferences)
        )

    if project:
        sections.append(
            "User project context:\n"
            + "\n".join(f"- {m['content']}" for m in project)
        )

    return {
        "text": "\n\n".join(sections),
        "history_count": len(history),
        "memory_ids": [m["memory_id"] for m in relevant]
    }
