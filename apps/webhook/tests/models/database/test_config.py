from collections.abc import AsyncGenerator
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from src.models.database.config import create_engine

MAX_CLOCK_SKEW_SECONDS = 2


@pytest.fixture
async def engine() -> AsyncGenerator[AsyncEngine, None]:
    engine = create_engine()

    yield engine

    await engine.dispose()


@pytest.mark.integration
async def test_session_timezone_is_utc(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        time_zone = (
            await connection.execute(text("SELECT @@session.time_zone"))
        ).scalar()
        database_now = (
            await connection.execute(text("SELECT NOW()"))
        ).scalar()

    python_now = datetime.now(UTC).replace(tzinfo=None)

    assert time_zone == "+00:00"
    assert database_now is not None
    assert abs((python_now - database_now).total_seconds()) < (
        MAX_CLOCK_SKEW_SECONDS
    )


@pytest.mark.integration
async def test_global_timezone_is_utc(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        time_zone = (
            await connection.execute(text("SELECT @@global.time_zone"))
        ).scalar()

    assert time_zone == "+00:00"
