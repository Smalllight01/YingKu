import asyncio
import os
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings


def normalize_database_url(url: str) -> str:
    """Return a SQLAlchemy async URL for the configured database."""
    if url.startswith("postgres://"):
        return "postgresql+asyncpg://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url[len("postgresql://"):]
    if not url.startswith("postgresql+asyncpg://"):
        raise ValueError("DATABASE_URL must use postgresql+asyncpg:// or postgres://")
    return url


DATABASE_URL = normalize_database_url(settings.DATABASE_URL)

engine_options = {"echo": False}
engine_options.update(
    {
        "pool_size": 10,
        "max_overflow": 20,
        "pool_pre_ping": True,
        "pool_recycle": 1800,
    }
)

engine = create_async_engine(DATABASE_URL, **engine_options)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session() as session:
        try:
            yield session
        finally:
            await session.close()


async def init_db():
    """Initialize the Postgres database by running Alembic migrations.

    For existing databases created before Alembic was introduced, the first run
    will stamp the current schema as the initial revision so subsequent
    migrations apply cleanly.
    """
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    alembic_ini = os.path.join(os.path.dirname(__file__), "..", "alembic.ini")
    if not os.path.exists(alembic_ini):
        # Fallback: alembic not configured, use legacy create_all
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        return

    alembic_cfg = Config(alembic_ini)

    # Detect if this is an existing database without alembic tracking
    async with engine.connect() as conn:
        tables = await conn.run_sync(lambda sync_conn: inspect(sync_conn).get_table_names())

    loop = asyncio.get_running_loop()
    if tables and "alembic_version" not in tables:
        # Existing database: stamp with initial revision
        await loop.run_in_executor(None, lambda: command.stamp(alembic_cfg, "001"))
    else:
        # Fresh database: run all migrations
        await loop.run_in_executor(None, lambda: command.upgrade(alembic_cfg, "head"))
