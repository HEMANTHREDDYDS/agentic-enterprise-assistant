"""One-time, idempotent setup of the Phase 7 memory database.

Run as the admin role (DATABASE_URL):

    python -m memory.setup            # enterprise_memory
    python -m memory.setup --test     # enterprise_memory_test

Creates (if missing) the restricted memory_user role, a
separate database, the memory schema, the LangGraph
checkpoint tables and least-privilege grants. Never drops or
truncates anything.

memory_user privileges:
- CONNECT to the memory databases only (PUBLIC revoked)
- threads:   SELECT, INSERT, UPDATE
- messages:  SELECT, INSERT
- memories:  SELECT, INSERT, DELETE (user deletion)
- approval_decisions, report_exports, audit_logs:
             SELECT, INSERT only (no UPDATE/DELETE)
- checkpoint tables: SELECT, INSERT, UPDATE, DELETE
- no CREATE anywhere, no access to enterprise_db data
"""

import argparse

import psycopg
from psycopg import sql
from pathlib import Path

from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy.engine import make_url

from config.settings import settings


ROLE = "memory_user"

SCHEMA_FILE = Path(__file__).with_name("schema.sql")

CHECKPOINT_TABLES = (
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
    "checkpoint_migrations"
)


def admin_conninfo(database: str | None = None) -> str:

    url = make_url(settings.DATABASE_URL)

    if database:
        url = url.set(database=database)

    return url.set(
        drivername="postgresql"
    ).render_as_string(hide_password=False)


def ensure_role_and_database(database: str):

    if not settings.MEMORY_DB_PASSWORD:
        raise SystemExit("MEMORY_DB_PASSWORD is missing")

    with psycopg.connect(
        admin_conninfo(),
        autocommit=True
    ) as connection:

        exists = connection.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s",
            (ROLE,)
        ).fetchone()

        if not exists:
            connection.execute(
                sql.SQL("CREATE ROLE {} LOGIN").format(
                    sql.Identifier(ROLE)
                )
            )

        connection.execute(
            sql.SQL(
                "ALTER ROLE {} WITH LOGIN PASSWORD {} "
                "NOSUPERUSER NOCREATEDB NOCREATEROLE "
                "NOINHERIT NOREPLICATION NOBYPASSRLS"
            ).format(
                sql.Identifier(ROLE),
                sql.Literal(settings.MEMORY_DB_PASSWORD)
            )
        )

        connection.execute(
            sql.SQL(
                "ALTER ROLE {} SET statement_timeout = '10s'"
            ).format(sql.Identifier(ROLE))
        )

        exists = connection.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s",
            (database,)
        ).fetchone()

        if not exists:
            connection.execute(
                sql.SQL("CREATE DATABASE {}").format(
                    sql.Identifier(database)
                )
            )

        connection.execute(
            sql.SQL(
                "REVOKE ALL ON DATABASE {} FROM PUBLIC"
            ).format(sql.Identifier(database))
        )

        connection.execute(
            sql.SQL(
                "GRANT CONNECT ON DATABASE {} TO {}"
            ).format(
                sql.Identifier(database),
                sql.Identifier(ROLE)
            )
        )


def apply_schema_and_grants(database: str):

    conninfo = admin_conninfo(database)

    with psycopg.connect(conninfo, autocommit=True) as connection:

        connection.execute(SCHEMA_FILE.read_text())

        connection.execute(
            "REVOKE CREATE ON SCHEMA public FROM PUBLIC"
        )

    # LangGraph checkpoint tables, created by the admin so
    # the application role needs no CREATE privilege.
    with psycopg.connect(
        conninfo,
        autocommit=True,
        prepare_threshold=0
    ) as connection:

        PostgresSaver(connection).setup()

    role = sql.Identifier(ROLE)

    statements = [

        sql.SQL("GRANT USAGE ON SCHEMA memory, public TO {}"),

        sql.SQL(
            "REVOKE ALL ON ALL TABLES IN SCHEMA memory FROM {}"
        ),

        sql.SQL(
            "GRANT SELECT, INSERT, UPDATE "
            "ON memory.conversation_threads TO {}"
        ),

        sql.SQL(
            "GRANT SELECT, INSERT "
            "ON memory.conversation_messages TO {}"
        ),

        sql.SQL(
            "GRANT SELECT, INSERT, DELETE "
            "ON memory.user_memories TO {}"
        ),

        sql.SQL(
            "GRANT SELECT, INSERT ON memory.approval_decisions, "
            "memory.report_exports, memory.audit_logs, "
            "memory.run_metrics TO {}"
        ),

        # Phase 9: read users; update only login bookkeeping.
        sql.SQL("GRANT SELECT ON memory.app_users TO {}"),

        sql.SQL(
            "GRANT UPDATE (failed_logins, locked_until, "
            "last_login_at) ON memory.app_users TO {}"
        ),

        sql.SQL(
            "GRANT USAGE ON ALL SEQUENCES IN SCHEMA memory TO {}"
        ),

        sql.SQL(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON "
            + ", ".join(f"public.{t}" for t in CHECKPOINT_TABLES)
            + " TO {}"
        )

    ]

    with psycopg.connect(conninfo, autocommit=True) as connection:

        for statement in statements:
            connection.execute(statement.format(role))

        connection.execute(
            sql.SQL(
                "ALTER ROLE {} IN DATABASE {} "
                "SET search_path = public, memory"
            ).format(role, sql.Identifier(database))
        )


def setup(database: str):

    ensure_role_and_database(database)

    apply_schema_and_grants(database)

    print(f"Memory database ready: {database}")


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--test",
        action="store_true",
        help="set up the isolated test database"
    )

    args = parser.parse_args()

    setup(
        settings.MEMORY_TEST_DB_NAME
        if args.test
        else settings.MEMORY_DB_NAME
    )


if __name__ == "__main__":
    main()
