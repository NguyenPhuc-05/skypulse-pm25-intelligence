from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from forecast_app.models import Base, SkyPulseUser


def normalize_async_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql+asyncpg://" + url.removeprefix("postgres://")
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url.removeprefix("postgresql://")
    return url


class Database:
    def __init__(self, url: str) -> None:
        normalized = normalize_async_database_url(url)
        connect_args = {"check_same_thread": False} if normalized.startswith("sqlite") else {}
        self.engine: AsyncEngine = create_async_engine(
            normalized,
            pool_pre_ping=True,
            connect_args=connect_args,
        )
        self.sessions = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

    async def create_schema(self) -> None:
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    async def provision_profile(self, user_id: str) -> None:
        insert = sqlite_insert if self.engine.dialect.name == "sqlite" else postgres_insert
        statement = insert(SkyPulseUser).values(user_id=user_id)
        async with self.sessions.begin() as session:
            await session.execute(statement.on_conflict_do_nothing(index_elements=[SkyPulseUser.user_id]))

    async def ping(self) -> bool:
        try:
            async with self.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except SQLAlchemyError:
            return False
        return True

    async def dispose(self) -> None:
        await self.engine.dispose()

    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.sessions() as session:
            yield session
