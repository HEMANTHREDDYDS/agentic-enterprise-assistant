from sqlalchemy import create_engine

from config.settings import settings


agent_engine = create_engine(

    settings.AGENT_DATABASE_URL,

    pool_pre_ping=True,

    pool_size=3,

    max_overflow=5

)