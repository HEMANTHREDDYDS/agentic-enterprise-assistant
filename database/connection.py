from sqlalchemy import create_engine, text

from config.settings import settings


engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10
)


def test_connection():

    with engine.connect() as connection:

        result = connection.execute(
            text("SELECT current_database()")
        )

        database_name = result.scalar()

        print(
            f"Successfully connected to: "
            f"{database_name}"
        )

        return database_name


if __name__ == "__main__":

    test_connection()