import pytest

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from database.agent_connection import agent_engine

# Needs the local PostgreSQL database or Ollama; skipped in CI.
pytestmark = pytest.mark.integration


def test_read_access():

    with agent_engine.connect() as connection:

        result = connection.execute(
            text(
                """
                SELECT COUNT(*)
                FROM enterprise.customers
                """
            )
        )

        count = result.scalar()

        assert count > 0


def test_write_access_blocked():

    with agent_engine.connect() as connection:

        with pytest.raises(DBAPIError) as error:

            connection.execute(
                text(
                    """
                    UPDATE enterprise.customers
                    SET tenure = tenure
                    WHERE FALSE
                    """
                )
            )

        assert error.value.orig.sqlstate in (
            "25006",
            "42501"
        )


def test_write_privileges_not_granted():

    with agent_engine.connect() as connection:

        result = connection.execute(
            text(
                """
                SELECT has_table_privilege(
                    current_user,
                    'enterprise.customers',
                    'UPDATE'
                )
                """
            )
        )

        assert result.scalar() is False