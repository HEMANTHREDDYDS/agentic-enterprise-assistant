"""Create the Phase 8 view and grant it to the agent role.

    python -m ml.setup_db      (administrator, idempotent)
"""

from pathlib import Path

from sqlalchemy import text

from database.connection import engine


VIEW_NAME = "v_churn_risk_summary"
VIEWS_FILE = Path(__file__).resolve().parent.parent / "database" / "views.sql"


def view_sql() -> str:

    source = VIEWS_FILE.read_text()
    start = source.index(
        f"CREATE OR REPLACE VIEW enterprise.{VIEW_NAME}"
    )
    end = source.index(";", start)

    return source[start:end + 1]


def main():

    with engine.begin() as connection:
        connection.execute(text(view_sql()))
        connection.execute(text(
            f"GRANT SELECT ON enterprise.{VIEW_NAME} TO enterprise_agent"
        ))

    print(f"enterprise.{VIEW_NAME} created and granted to enterprise_agent")


if __name__ == "__main__":
    main()
