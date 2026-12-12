"""Administrator CLI for application users.

    python -m backend.users create  <user_id> --role analyst|approver
    python -m backend.users password <user_id>
    python -m backend.users role     <user_id> analyst|approver
    python -m backend.users disable  <user_id>
    python -m backend.users enable   <user_id>
    python -m backend.users list
    add --test to use the test database

Runs with the administrator database account; the API's own
role cannot create users or change roles or passwords.
Passwords are read with getpass (never from arguments).
"""

import argparse
import getpass
import os
import secrets

import psycopg

from backend.auth import MIN_PASSWORD_LENGTH, ROLES, hash_password
from config.settings import settings
from memory.security import validate_user_id
from memory.setup import admin_conninfo


def _connect(test: bool):

    database = (
        settings.MEMORY_TEST_DB_NAME if test else settings.MEMORY_DB_NAME
    )

    return psycopg.connect(admin_conninfo(database), autocommit=True)


def _generate_password() -> str:
    """Readable random password, shown once on this terminal."""

    words = secrets.token_urlsafe(12).replace("-", "x").replace("_", "y")

    return f"{words[:4]}-{words[4:8]}-{words[8:12]}-{words[12:16]}"


def _read_password(generate: bool = False) -> str:

    if generate:
        password = _generate_password()
        print()
        print("  Your new password (copy it now; it is not stored anywhere):")
        print()
        print(f"      {password}")
        print()
        return password

    # For scripted test setup only; never for real users.
    from_env = os.environ.get("APP_USER_PASSWORD")

    if from_env:
        return from_env

    while True:

        first = getpass.getpass(
            f"New password (at least {MIN_PASSWORD_LENGTH} characters): "
        )

        if len(first) < MIN_PASSWORD_LENGTH:
            print(
                f"Too short ({len(first)} characters). "
                f"Use at least {MIN_PASSWORD_LENGTH}; try again."
            )
            continue

        if getpass.getpass("Repeat password: ") != first:
            print("Passwords do not match; try again.")
            continue

        return first


def create_user(connection, user_id: str, role: str, password: str):

    user_id = validate_user_id(user_id.strip().lower())

    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")

    connection.execute(
        """
        INSERT INTO memory.app_users (user_id, password_hash, role)
        VALUES (%s, %s, %s)
        """,
        (user_id, hash_password(password), role)
    )


def set_password(connection, user_id: str, password: str) -> bool:

    return connection.execute(
        """
        UPDATE memory.app_users
        SET password_hash = %s, password_changed_at = now(),
            failed_logins = 0, locked_until = NULL
        WHERE user_id = %s
        """,
        (hash_password(password), user_id)
    ).rowcount == 1


def set_role(connection, user_id: str, role: str) -> bool:

    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")

    return connection.execute(
        "UPDATE memory.app_users SET role = %s WHERE user_id = %s",
        (role, user_id)
    ).rowcount == 1


def set_active(connection, user_id: str, active: bool) -> bool:

    return connection.execute(
        "UPDATE memory.app_users SET is_active = %s WHERE user_id = %s",
        (active, user_id)
    ).rowcount == 1


def main():

    parser = argparse.ArgumentParser(description="Manage API users")
    parser.add_argument("command", choices=[
        "create", "password", "role", "disable", "enable", "list"
    ])
    parser.add_argument("user_id", nargs="?")
    parser.add_argument("value", nargs="?", help="role for 'role'")
    parser.add_argument("--role", default="analyst", choices=ROLES)
    parser.add_argument("--test", action="store_true")
    parser.add_argument(
        "--generate", action="store_true",
        help="create a random password and show it once",
    )
    args = parser.parse_args()

    with _connect(args.test) as connection:

        if args.command == "list":
            for row in connection.execute(
                "SELECT user_id, role, is_active, last_login_at "
                "FROM memory.app_users ORDER BY user_id"
            ):
                print(*row, sep="\t")
            return

        if not args.user_id:
            raise SystemExit("user_id is required")

        args.user_id = args.user_id.strip().lower()

        if args.command == "create":
            create_user(
                connection, args.user_id, args.role,
                _read_password(args.generate),
            )
            print(f"Created {args.user_id} ({args.role})")
            return

        if args.command == "password":
            done = set_password(
                connection, args.user_id, _read_password(args.generate)
            )
        elif args.command == "role":
            done = set_role(connection, args.user_id, args.value or "")
        else:
            done = set_active(
                connection, args.user_id, args.command == "enable"
            )

        print("Updated" if done else "No such user")


if __name__ == "__main__":
    main()
