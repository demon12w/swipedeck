"""
SQLAlchemy 2.0 async engine and session factory.

Single source of truth for DB connection. All models import Base from here.
Ref: https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html
"""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import Settings


class Base(DeclarativeBase):
    """Base class for all ORM models."""
    pass


# These are initialized in setup_db() at app startup
_engine = None
_session_factory = None


def setup_db(settings: Settings) -> None:
    """Create engine and session factory. Called once at startup."""
    global _engine, _session_factory

    _engine = create_async_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_recycle=settings.db_pool_recycle,
        # Never log SQL in production — may contain PII in parameters
        echo=settings.debug and settings.app_env == "development",
    )

    _session_factory = async_sessionmaker(
        bind=_engine,
        class_=AsyncSession,
        expire_on_commit=False,  # Avoid lazy-load issues in async context
    )


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that yields an async DB session.
    Commits on success, rolls back on exception.

    Usage:
        @router.get("/things")
        async def get_things(db: AsyncSession = Depends(get_db)):
            ...
    """
    if _session_factory is None:
        raise RuntimeError("Database not initialized. Call setup_db() first.")

    async with _session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def close_db() -> None:
    """Dispose engine on shutdown. Closes all pooled connections."""
    global _engine
    if _engine is not None:
        await _engine.dispose()
        _engine = None
