"""Retention and cleanup for the memory database (admin).

    python -m memory.retention --days 90           # dry run
    python -m memory.retention --days 90 --apply   # delete

Removes threads not updated for --days, with their messages,
approval decisions, export records and LangGraph checkpoints,
and audit entries older than --audit-days (default 365).

Runs as the admin role because the application role cannot
delete threads, decisions or audit entries. Deleting a user's
long-term memories (MemoryStore.delete) does not remove old
checkpoints or audit entries; this job is the separate
retention path for those. Exported report files in reports/
are not deleted here.
"""

import argparse

import psycopg

from config.settings import settings
from memory.setup import admin_conninfo


def cleanup(database: str, days: int, audit_days: int, apply: bool) -> dict:

    if days < 1 or audit_days < 1:
        raise SystemExit("--days and --audit-days must be at least 1")

    with psycopg.connect(admin_conninfo(database)) as connection:

        old_threads = [
            str(row[0])
            for row in connection.execute(
                """
                SELECT thread_id
                FROM memory.conversation_threads
                WHERE updated_at < now() - make_interval(days => %s)
                """,
                (days,)
            )
        ]

        old_audit = connection.execute(
            """
            SELECT count(*) FROM memory.audit_logs
            WHERE event_time < now() - make_interval(days => %s)
            """,
            (audit_days,)
        ).fetchone()[0]

        summary = {
            "threads": len(old_threads),
            "audit_entries": old_audit,
            "applied": apply
        }

        if not apply:
            return summary

        for statement in (
            "DELETE FROM memory.report_exports WHERE thread_id = ANY(%s::uuid[])",
            "DELETE FROM memory.approval_decisions WHERE thread_id = ANY(%s::uuid[])",
            "DELETE FROM memory.conversation_messages WHERE thread_id = ANY(%s::uuid[])",
            "DELETE FROM checkpoint_writes WHERE thread_id = ANY(%s::text[])",
            "DELETE FROM checkpoint_blobs WHERE thread_id = ANY(%s::text[])",
            "DELETE FROM checkpoints WHERE thread_id = ANY(%s::text[])",
            "DELETE FROM memory.conversation_threads WHERE thread_id = ANY(%s::uuid[])",
        ):
            connection.execute(statement, (old_threads,))

        connection.execute(
            """
            DELETE FROM memory.audit_logs
            WHERE event_time < now() - make_interval(days => %s)
            """,
            (audit_days,)
        )

        connection.commit()

    return summary


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument("--days", type=int, default=90)

    parser.add_argument("--audit-days", type=int, default=365)

    parser.add_argument("--apply", action="store_true")

    parser.add_argument("--test", action="store_true")

    args = parser.parse_args()

    database = (
        settings.MEMORY_TEST_DB_NAME
        if args.test
        else settings.MEMORY_DB_NAME
    )

    print(cleanup(database, args.days, args.audit_days, args.apply))


if __name__ == "__main__":
    main()
