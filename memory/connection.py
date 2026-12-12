"""Connections to the memory database as memory_user."""

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url

from config.settings import settings


def memory_url(database: str | None = None) -> str:

    if not settings.MEMORY_DATABASE_URL:
        raise RuntimeError(
            "MEMORY_DATABASE_URL is not configured; "
            "run python -m memory.setup first"
        )

    url = make_url(settings.MEMORY_DATABASE_URL)

    if database:
        url = url.set(database=database)

    return url.render_as_string(hide_password=False)


def create_memory_engine(url: str | None = None) -> Engine:

    return create_engine(
        url or memory_url(),
        pool_pre_ping=True,
        pool_size=3,
        max_overflow=5
    )


def create_checkpointer(
    url: str | None = None
) -> tuple[ConnectionPool, PostgresSaver]:
    """A pooled PostgresSaver. The caller keeps the pool
    open for as long as the graph runs, then closes it."""

    conninfo = make_url(url or memory_url()).set(
        drivername="postgresql"
    ).render_as_string(hide_password=False)

    pool = ConnectionPool(
        conninfo,
        min_size=1,
        max_size=5,
        open=True,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row
        }
    )

    return pool, PostgresSaver(pool)
