"""Password login and signed access tokens.

- Passwords are hashed with Argon2id. Unknown users are
  checked against a dummy hash so timing does not reveal
  which user ids exist.
- After AUTH_MAX_FAILED_LOGINS failures an account is locked
  for AUTH_LOCKOUT_MINUTES.
- Tokens are HS256 JWTs carrying only the user id and
  times. Role and active status are read from the database
  on every request, and tokens issued before the last
  password change are refused.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from sqlalchemy import text

from config.settings import settings
from memory.audit import write_audit
from memory.security import validate_user_id


ALGORITHM = "HS256"
ISSUER = "agentic-enterprise-assistant"
MIN_SECRET_LENGTH = 32
MIN_PASSWORD_LENGTH = 12
ROLES = ("analyst", "approver")

hasher = PasswordHasher()

_DUMMY_HASH = hasher.hash("dummy-password-for-timing")


class AuthError(Exception):
    """Login or token failure. Messages are safe to show."""


@dataclass(frozen=True)
class User:

    user_id: str
    role: str


def require_secret() -> str:

    secret = settings.AUTH_JWT_SECRET

    if len(secret) < MIN_SECRET_LENGTH:
        raise RuntimeError(
            "AUTH_JWT_SECRET must be set to at least "
            f"{MIN_SECRET_LENGTH} characters"
        )

    return secret


def hash_password(password: str) -> str:

    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters"
        )

    return hasher.hash(password)


def _now() -> datetime:

    return datetime.now(timezone.utc)


def _load(connection, user_id: str):

    return connection.execute(
        text(
            """
            SELECT user_id, password_hash, role, is_active,
                   failed_logins, locked_until, password_changed_at
            FROM memory.app_users
            WHERE user_id = :u
            """
        ),
        {"u": user_id}
    ).mappings().first()


def _dummy_verify(password) -> None:

    try:
        hasher.verify(_DUMMY_HASH, password or "")
    except VerifyMismatchError:
        pass


def authenticate(engine, user_id: str, password: str) -> User:
    """Return the user or raise AuthError (same message for
    every failure reason)."""

    failure = AuthError("Invalid user id or password")

    try:
        # User ids are case-insensitive: stored and matched in
        # lower case, so "Hemanth" logs in as "hemanth".
        user_id = validate_user_id((user_id or "").strip().lower())
    except Exception:  # noqa: BLE001
        _dummy_verify(password)
        raise failure from None

    with engine.begin() as connection:

        row = _load(connection, user_id)

        if row is None:
            _dummy_verify(password)
            write_audit(engine, "login", "unknown_user",
                        user_id=user_id)
            raise failure

        if row["locked_until"] and row["locked_until"] > _now():
            write_audit(engine, "login", "locked", user_id=user_id)
            raise AuthError(
                "Account temporarily locked after failed logins"
            )

        try:
            hasher.verify(row["password_hash"], password or "")
            valid = True
        except (VerifyMismatchError, InvalidHashError):
            valid = False

        if not valid or not row["is_active"]:

            failed = row["failed_logins"] + 1
            locked = None

            if failed >= settings.AUTH_MAX_FAILED_LOGINS:
                locked = _now() + timedelta(
                    minutes=settings.AUTH_LOCKOUT_MINUTES
                )
                failed = 0

            connection.execute(
                text(
                    """
                    UPDATE memory.app_users
                    SET failed_logins = :f, locked_until = :l
                    WHERE user_id = :u
                    """
                ),
                {"f": failed, "l": locked, "u": user_id}
            )

            outcome = "inactive" if valid else (
                "locked_out" if locked else "bad_password"
            )

        else:

            connection.execute(
                text(
                    """
                    UPDATE memory.app_users
                    SET failed_logins = 0, locked_until = NULL,
                        last_login_at = now()
                    WHERE user_id = :u
                    """
                ),
                {"u": user_id}
            )

            outcome = "ok"

    write_audit(engine, "login", outcome, user_id=user_id)

    if outcome != "ok":
        raise failure

    return User(user_id=row["user_id"], role=row["role"])


def create_token(user_id: str) -> tuple[str, int]:

    issued = _now()
    lifetime = settings.AUTH_TOKEN_MINUTES * 60

    token = jwt.encode(
        {
            "sub": user_id,
            "iss": ISSUER,
            "iat": issued,
            "exp": issued + timedelta(seconds=lifetime),
            "jti": uuid4().hex
        },
        require_secret(),
        algorithm=ALGORITHM
    )

    return token, lifetime


def user_from_token(engine, token: str) -> User:

    try:
        claims = jwt.decode(
            token,
            require_secret(),
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            options={"require": ["sub", "iat", "exp", "iss"]}
        )
    except jwt.PyJWTError:
        raise AuthError("Invalid or expired token") from None

    with engine.connect() as connection:
        row = _load(connection, str(claims["sub"]))

    if row is None or not row["is_active"]:
        raise AuthError("Invalid or expired token")

    issued = datetime.fromtimestamp(claims["iat"], tz=timezone.utc)

    # Tokens are second-resolution; allow the same second.
    if issued + timedelta(seconds=1) < row["password_changed_at"]:
        raise AuthError("Invalid or expired token")

    return User(user_id=row["user_id"], role=row["role"])


def approver_check(engine):
    """Reviewer rule for the runner, from database roles."""

    def check(reviewer_id: str, owner_id: str) -> bool:

        with engine.connect() as connection:
            row = _load(connection, reviewer_id)

        if row is None or not row["is_active"]:
            return False

        is_approver = row["role"] == "approver"

        if settings.AUTH_REQUIRE_INDEPENDENT_APPROVAL:
            return is_approver and reviewer_id != owner_id

        return reviewer_id == owner_id or is_approver

    return check
