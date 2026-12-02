import asyncio
import os
from collections.abc import AsyncGenerator
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

pytestmark = pytest.mark.integration

REQUIRED_ENV = (
    "DATABASE_HOST",
    "DATABASE_USER",
    "DATABASE_PASSWORD",
    "DATABASE_NAME",
    "DATABASE_PORT",
)

CONCURRENT_CALLS = 20
GATEWAY_MAX_LENGTH = 100
NEW_EVENT = 1
DUPLICATE_EVENT = 0
EXPECTED_LEADS = 1
EXPECTED_ROWS = 1
NO_OPEN_TRANSACTIONS = 0

CALL_SP = text(
    """
    CALL sp_insert_lead(
        :name,
        :email,
        :phone,
        :phone_valid,
        :gateway,
        :transaction_id,
        :product_name,
        :amount,
        :event,
        :correlation_id,
        :gateway_transaction_time,
        :lag_seconds
    )
    """
)

# MySQL 8 não expõe @@in_transaction (variável existente no MariaDB).
# O equivalente é verificar se a conexão atual tem transação ativa no InnoDB.
CURRENT_TRANSACTION = text(
    """
    SELECT COUNT(*)
    FROM information_schema.innodb_trx
    WHERE trx_mysql_thread_id = CONNECTION_ID()
    """
)


def _sp_params(email: str, **overrides: Any) -> dict[str, Any]:
    params: dict[str, Any] = {
        "name": "Integration Test",
        "email": email,
        "phone": "5519999999999",
        "phone_valid": True,
        "gateway": "integration",
        "transaction_id": "tx-1",
        "product_name": "Curso Python",
        "amount": Decimal("99.90"),
        "event": "order.approved",
        "correlation_id": f"corr-{uuid4().hex}",
        "gateway_transaction_time": datetime(2026, 12, 1, 10, 0, 0),
        "lag_seconds": 5,
    }
    params.update(overrides)
    return params


async def _call_sp(
    session: AsyncSession,
    params: dict[str, Any],
) -> Any:
    result = await session.execute(CALL_SP, params)
    rows = result.fetchall()
    result.close()
    return rows[0]


async def _delete_lead_data(session: AsyncSession, email: str) -> None:
    await session.rollback()
    await session.execute(
        text(
            """
            DELETE lead_events
            FROM lead_events
            JOIN orders ON orders.id = lead_events.order_id
            JOIN leads ON leads.id = orders.lead_id
            WHERE leads.email = :email
            """
        ),
        {"email": email},
    )
    await session.execute(
        text(
            """
            DELETE orders
            FROM orders
            JOIN leads ON leads.id = orders.lead_id
            WHERE leads.email = :email
            """
        ),
        {"email": email},
    )
    await session.execute(
        text("DELETE FROM leads WHERE email = :email"),
        {"email": email},
    )
    await session.commit()


@pytest_asyncio.fixture
async def engine() -> AsyncGenerator[AsyncEngine, None]:
    if not all(os.getenv(name) for name in REQUIRED_ENV):
        pytest.skip("MySQL de integração não configurado")

    from src.infrastructure.database.engine import (  # noqa: PLC0415
        create_engine,
    )

    database_engine = create_engine()

    try:
        async with database_engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        await database_engine.dispose()
        pytest.skip(f"MySQL de integração indisponível: {exc}")

    try:
        yield database_engine
    finally:
        await database_engine.dispose()


def _session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


@pytest_asyncio.fixture
async def session(engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    async with _session_factory(engine)() as database_session:
        yield database_session


@pytest_asyncio.fixture
async def lead_email(engine: AsyncEngine) -> AsyncGenerator[str, None]:
    email = f"sp-{uuid4().hex}@gex.test"
    yield email
    async with _session_factory(engine)() as cleanup_session:
        await _delete_lead_data(cleanup_session, email)


@pytest.mark.asyncio
async def test_same_arguments_are_idempotent(
    session: AsyncSession,
    lead_email: str,
) -> None:
    # O SQLAlchemy liga CLIENT_FOUND_ROWS. Este teste falha se a procedure
    # calcular is_new_event apenas com ROW_COUNT() sobre ON DUPLICATE KEY.
    params = _sp_params(lead_email)

    first = await _call_sp(session, params)
    second = await _call_sp(session, params)

    assert first.is_new_event == NEW_EVENT
    assert second.is_new_event == DUPLICATE_EVENT
    assert first.lead_id == second.lead_id
    assert first.order_id == second.order_id

    event_count = (
        await session.execute(
            text(
                "SELECT COUNT(*) FROM lead_events WHERE order_id = :order_id"
            ),
            {"order_id": first.order_id},
        )
    ).scalar_one()
    assert event_count == NEW_EVENT


@pytest.mark.asyncio
async def test_concurrent_calls_create_only_one_lead(
    engine: AsyncEngine,
    lead_email: str,
) -> None:
    factory = _session_factory(engine)

    async def call(index: int) -> Any:
        async with factory() as database_session:
            return await _call_sp(
                database_session,
                _sp_params(lead_email, transaction_id=f"tx-{index}"),
            )

    results = await asyncio.gather(
        *(call(index) for index in range(CONCURRENT_CALLS)),
        return_exceptions=True,
    )

    errors = [
        result for result in results if isinstance(result, BaseException)
    ]
    assert errors == []

    async with factory() as database_session:
        lead_count = (
            await database_session.execute(
                text("SELECT COUNT(*) FROM leads WHERE email = :email"),
                {"email": lead_email},
            )
        ).scalar_one()
        order_count = (
            await database_session.execute(
                text(
                    "SELECT COUNT(*) FROM orders "
                    "JOIN leads ON leads.id = orders.lead_id "
                    "WHERE leads.email = :email"
                ),
                {"email": lead_email},
            )
        ).scalar_one()

    assert lead_count == EXPECTED_LEADS
    assert order_count == CONCURRENT_CALLS

    lead_ids = {result.lead_id for result in results}
    assert len(lead_ids) == EXPECTED_LEADS


@pytest.mark.asyncio
async def test_concurrent_duplicate_events_report_one_new(
    engine: AsyncEngine,
    lead_email: str,
) -> None:
    factory = _session_factory(engine)
    params = _sp_params(lead_email, transaction_id="tx-duplicate")

    async def call() -> Any:
        async with factory() as database_session:
            return await _call_sp(database_session, params)

    results = await asyncio.gather(
        *(call() for _ in range(CONCURRENT_CALLS)),
        return_exceptions=True,
    )

    errors = [
        result for result in results if isinstance(result, BaseException)
    ]
    assert errors == []

    new_events = sum(result.is_new_event for result in results)
    assert new_events == NEW_EVENT

    async with factory() as database_session:
        lead_count = (
            await database_session.execute(
                text("SELECT COUNT(*) FROM leads WHERE email = :email"),
                {"email": lead_email},
            )
        ).scalar_one()
        order_count = (
            await database_session.execute(
                text(
                    "SELECT COUNT(*) FROM orders "
                    "JOIN leads ON leads.id = orders.lead_id "
                    "WHERE leads.email = :email"
                ),
                {"email": lead_email},
            )
        ).scalar_one()
        event_count = (
            await database_session.execute(
                text(
                    "SELECT COUNT(*) FROM lead_events "
                    "JOIN orders ON orders.id = lead_events.order_id "
                    "JOIN leads ON leads.id = orders.lead_id "
                    "WHERE leads.email = :email"
                ),
                {"email": lead_email},
            )
        ).scalar_one()

    assert lead_count == EXPECTED_ROWS
    assert order_count == EXPECTED_ROWS
    assert event_count == EXPECTED_ROWS


@pytest.mark.asyncio
async def test_error_resignals_and_leaves_no_open_transaction(
    session: AsyncSession,
    lead_email: str,
) -> None:
    params = _sp_params(
        lead_email,
        gateway="g" * (GATEWAY_MAX_LENGTH + 1),
    )

    with pytest.raises(SQLAlchemyError) as exc_info:
        await _call_sp(session, params)

    assert "1406" in str(exc_info.value)

    open_transactions = (
        await session.execute(CURRENT_TRANSACTION)
    ).scalar_one()
    assert open_transactions == NO_OPEN_TRANSACTIONS

    lead_count = (
        await session.execute(
            text("SELECT COUNT(*) FROM leads WHERE email = :email"),
            {"email": lead_email},
        )
    ).scalar_one()
    assert lead_count == NO_OPEN_TRANSACTIONS
