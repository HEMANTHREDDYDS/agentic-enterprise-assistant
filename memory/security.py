"""Identity and ownership checks for the memory layer.

User ids must come from a trusted source (an authenticated
session in Phase 9; a development-only setting in the CLI),
never from model output or document content.
"""

import re
from uuid import UUID

from config.settings import settings


USER_ID = re.compile(r"^[A-Za-z0-9_.@-]{1,128}$")


class AccessDenied(PermissionError):
    """Raised for missing or foreign resources alike, so
    callers cannot probe which thread ids exist."""


class ApprovalError(Exception):

    def __init__(self, code: str, message: str):

        super().__init__(f"[{code}] {message}")

        self.code = code

        self.message = message


def validate_user_id(user_id: str) -> str:

    if not isinstance(user_id, str) or not USER_ID.match(user_id):
        raise AccessDenied("Invalid user identity")

    return user_id


def parse_thread_id(thread_id) -> str:

    try:
        return str(UUID(str(thread_id)))
    except (ValueError, TypeError):
        raise AccessDenied("Unknown thread") from None


def parse_uuid(value, label: str = "id") -> str:

    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError):
        raise ValueError(f"Invalid {label}") from None


def approver_ids() -> set[str]:

    return {
        item.strip()
        for item in settings.APPROVER_USER_IDS.split(",")
        if item.strip()
    }


def can_approve(reviewer_id: str, owner_id: str) -> bool:
    """Owners may approve their own reports; configured
    approvers may approve any report."""

    return reviewer_id == owner_id or reviewer_id in approver_ids()
