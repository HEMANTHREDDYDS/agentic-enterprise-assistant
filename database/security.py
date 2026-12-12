from psycopg import sql

from database.connection import engine
from config.settings import settings


def configure_agent_role():

    if not settings.AGENT_DB_PASSWORD:

        raise ValueError(
            "AGENT_DB_PASSWORD is missing"
        )

    with engine.begin() as connection:

        cursor = (
            connection.connection
            .driver_connection.cursor()
        )

        cursor.execute(
            """
            SELECT 1
            FROM pg_roles
            WHERE rolname = 'enterprise_agent'
            """
        )

        if cursor.fetchone() is None:

            cursor.execute(
                "CREATE ROLE enterprise_agent LOGIN"
            )

        cursor.execute(

            sql.SQL(
                "ALTER ROLE enterprise_agent "
                "WITH PASSWORD {} "
                "NOSUPERUSER NOCREATEDB NOCREATEROLE"
            ).format(
                sql.Literal(
                    settings.AGENT_DB_PASSWORD
                )
            )

        )

        statements = [

            """
            GRANT CONNECT ON DATABASE enterprise_db
            TO enterprise_agent
            """,

            """
            REVOKE CREATE ON SCHEMA public
            FROM PUBLIC
            """,

            """
            GRANT USAGE ON SCHEMA enterprise
            TO enterprise_agent
            """,

            """
            REVOKE ALL PRIVILEGES
            ON ALL TABLES IN SCHEMA enterprise
            FROM enterprise_agent
            """,

            """
            GRANT SELECT ON

                enterprise.customers,
                enterprise.sales,
                enterprise.support_tickets,
                enterprise.churn_predictions,
                enterprise.v_churn_summary,
                enterprise.v_monthly_revenue,
                enterprise.v_support_summary,
                enterprise.v_customer_360,
                enterprise.v_churn_risk_summary

            TO enterprise_agent
            """,

            """
            ALTER ROLE enterprise_agent
            SET default_transaction_read_only = on
            """,

            """
            ALTER ROLE enterprise_agent
            SET statement_timeout = '10s'
            """,

            """
            ALTER ROLE enterprise_agent
            SET search_path = enterprise, pg_catalog
            """

        ]

        for statement in statements:

            cursor.execute(statement)

        cursor.close()

    print("Read-only AI agent role configured")


if __name__ == "__main__":

    configure_agent_role()