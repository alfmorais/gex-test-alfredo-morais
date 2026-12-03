import os
from collections.abc import AsyncGenerator, Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, patch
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

from src.domain.enum.distribution_channel import DistributionChannel
from src.workers.consumer_worker import LeadReceivedWorker

pytestmark = pytest.mark.integration

REQUIRED_ENV = (
    "DATABASE_HOST",
    "DATABASE_USER",
    "DATABASE_PASSWORD",
    "DATABASE_NAME",
    "DATABASE_PORT",
)

CHANNELS = [channel.value for channel in DistributionChannel]
EXPECTED_LEADS = 1
EXPECTED_ORDERS = 2
EXPECTED_ATTEMPTS = 3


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


@pytest_asyncio.fixture
async def session_factory(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    from src.infrastructure.database.engine import (  # noqa: PLC0415
        make_session_factory,
    )

    return make_session_factory(engine)


async def _delete_lead_data(session: AsyncSession, email: str) -> None:
    await session.rollback()
    await session.execute(
        text(
            """
            DELETE distribution_status
            FROM distribution_status
            JOIN orders ON orders.id = distribution_status.order_id
            JOIN leads ON leads.id = orders.lead_id
            WHERE leads.email = :email
            """
        ),
        {"email": email},
    )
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
async def lead_email(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[str, None]:
    email = f"worker-{uuid4().hex}@gex.test"
    yield email
    async with session_factory() as cleanup_session:
        await _delete_lead_data(cleanup_session, email)


@pytest.fixture
def payload_factory(
    lead_email: str,
) -> Callable[[str], dict[str, Any]]:
    def build(transaction_id: str) -> dict[str, Any]:
        return {
            "gateway": "integration",
            "headers": {},
            "correlation_id": f"corr-{uuid4().hex}",
            "body": {
                "transaction_id": transaction_id,
                "transaction_time": datetime.now(UTC).isoformat(),
                "event": "order.approved",
                "idempotency_key": f"idem-{uuid4().hex}",
                "customer": {
                    "first_name": "Integration",
                    "last_name": "Test",
                    "email": lead_email,
                    "phone": "5519999999999",
                    "country": "BR",
                    "phone_valid": True,
                    "normalized_phone": "5519999999999",
                    "email_valid": True,
                },
                "product": {
                    "id": "product-1",
                    "name": "Curso Python",
                    "niche": "education",
                    "quantity": 1,
                },
                "payment": {
                    "status": "approved",
                    "amount_usd": Decimal("99.90"),
                    "method": "credit_card",
                },
            },
        }

    return build


class _FailOncePublisher:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.failures = 0
        self._failed = False

    async def publish(self, queue_name: str, payload: dict) -> bool:
        self.calls.append((queue_name, payload))

        if not self._failed:
            self._failed = True
            self.failures += 1
            raise RuntimeError("publisher unavailable")

        return True


class _RecordingSessionFactory:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory
        self.sessions: list[AsyncSession] = []

    def __call__(self) -> AsyncSession:
        session = self._session_factory()
        self.sessions.append(session)
        return session


async def _order_summaries(
    session: AsyncSession,
    email: str,
) -> list[Any]:
    result = await session.execute(
        text(
            """
            SELECT
                orders.id AS order_id,
                COUNT(distribution_status.id) AS total,
                COUNT(DISTINCT distribution_status.channel) AS channels
            FROM orders
            JOIN leads ON leads.id = orders.lead_id
            LEFT JOIN distribution_status
                ON distribution_status.order_id = orders.id
            WHERE leads.email = :email
            GROUP BY orders.id
            ORDER BY orders.id
            """
        ),
        {"email": email},
    )
    return list(result.fetchall())


@pytest.mark.asyncio
async def test_failure_does_not_poison_next_message(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    lead_email: str,
    payload_factory: Callable[[str], dict[str, Any]],
) -> None:
    publisher = _FailOncePublisher()
    recording_factory = _RecordingSessionFactory(session_factory)
    worker = LeadReceivedWorker(
        consumer=AsyncMock(),
        publisher=publisher,
        session_factory=recording_factory,  # type: ignore[arg-type]
    )

    with patch(
        "src.workers.consumer_worker.asyncio.sleep",
        new=AsyncMock(),
    ) as sleep_mock:
        # A mensagem A falha depois de insert_lead (na publicação), no meio
        # da transação com as distribuições já em flush. O retry precisa
        # abrir uma sessão nova e a mensagem B não pode herdar o estado.
        await worker.handle(payload_factory(f"tx-a-{uuid4().hex}"))
        await worker.handle(payload_factory(f"tx-b-{uuid4().hex}"))

    assert publisher.failures == 1
    assert sleep_mock.await_count == 1
    assert len(recording_factory.sessions) == EXPECTED_ATTEMPTS
    assert len({id(session) for session in recording_factory.sessions}) == (
        EXPECTED_ATTEMPTS
    )
    # Nenhuma conexão pode continuar tomada depois do processamento.
    assert engine.pool.checkedout() == 0

    async with session_factory() as session:
        lead_count = (
            await session.execute(
                text("SELECT COUNT(*) FROM leads WHERE email = :email"),
                {"email": lead_email},
            )
        ).scalar_one()

        event_count = (
            await session.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM lead_events
                    JOIN orders ON orders.id = lead_events.order_id
                    JOIN leads ON leads.id = orders.lead_id
                    WHERE leads.email = :email
                    """
                ),
                {"email": lead_email},
            )
        ).scalar_one()

        summaries = await _order_summaries(session, lead_email)

    assert lead_count == EXPECTED_LEADS
    assert event_count == EXPECTED_ORDERS
    assert len(summaries) == EXPECTED_ORDERS

    for summary in summaries:
        assert summary.total == len(CHANNELS)
        assert summary.channels == len(CHANNELS)

    published_orders = {payload["order_id"] for _, payload in publisher.calls}
    assert published_orders == {summary.order_id for summary in summaries}
