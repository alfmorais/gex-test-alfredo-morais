import os
from collections.abc import AsyncGenerator, Callable
from datetime import UTC, datetime
from decimal import Decimal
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

from src.application.messages.lead_received_message import (
    LeadBody,
    LeadCustomer,
    LeadPayment,
    LeadProduct,
    LeadReceivedMessage,
)
from src.infrastructure.database.mysql_lead_repository import (
    MySQLLeadRepository,
)

pytestmark = pytest.mark.integration

REQUIRED_ENV = (
    "DATABASE_HOST",
    "DATABASE_USER",
    "DATABASE_PASSWORD",
    "DATABASE_NAME",
    "DATABASE_PORT",
)

LAG_SECONDS = 5
EXPECTED_LEADS = 1
EXPECTED_ORDERS = 3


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
async def lead_email(engine: AsyncEngine) -> AsyncGenerator[str, None]:
    email = f"repo-{uuid4().hex}@gex.test"
    yield email
    async with _session_factory(engine)() as cleanup_session:
        await _delete_lead_data(cleanup_session, email)


@pytest.fixture
def message_factory(
    lead_email: str,
) -> Callable[..., LeadReceivedMessage]:
    def build(
        transaction_id: str,
        event: str = "order.approved",
    ) -> LeadReceivedMessage:
        return LeadReceivedMessage(
            gateway="integration",
            headers={},
            correlation_id=f"corr-{uuid4().hex}",
            body=LeadBody(
                transaction_id=transaction_id,
                transaction_time=datetime.now(UTC),
                event=event,
                idempotency_key=f"idem-{uuid4().hex}",
                customer=LeadCustomer(
                    first_name="Integration",
                    last_name="Test",
                    email=lead_email,
                    phone="5519999999999",
                    country="BR",
                    phone_valid=True,
                    normalized_phone="5519999999999",
                    email_valid=True,
                ),
                product=LeadProduct(
                    id="product-1",
                    name="Curso Python",
                    niche="education",
                    quantity=1,
                ),
                payment=LeadPayment(
                    status="approved",
                    amount_usd=Decimal("99.90"),
                    method="credit_card",
                ),
            ),
        )

    return build


@pytest.mark.asyncio
async def test_three_consecutive_calls_same_session(
    session: AsyncSession,
    message_factory: Callable[..., LeadReceivedMessage],
) -> None:
    repository = MySQLLeadRepository(session)

    lead_ids: set[int] = set()
    order_ids: list[int] = []

    for index in range(EXPECTED_ORDERS):
        lead_id, order_id, is_new_event = await repository.insert_lead(
            message_factory(transaction_id=f"tx-{uuid4().hex}-{index}"),
            lag_seconds=LAG_SECONDS,
        )

        assert lead_id > 0
        assert order_id > 0
        assert is_new_event is True

        lead_ids.add(lead_id)
        order_ids.append(order_id)

    assert len(lead_ids) == EXPECTED_LEADS
    assert len(set(order_ids)) == EXPECTED_ORDERS

    # Se o CALL deixar resultados pendentes na conexão, o driver falha
    # aqui com "Commands out of sync".
    scalar = (await session.execute(text("SELECT 1"))).scalar()
    assert scalar == 1


@pytest.mark.asyncio
async def test_select_after_insert_lead_same_session(
    session: AsyncSession,
    message_factory: Callable[..., LeadReceivedMessage],
) -> None:
    repository = MySQLLeadRepository(session)

    await repository.insert_lead(
        message_factory(transaction_id=f"tx-{uuid4().hex}"),
        lag_seconds=LAG_SECONDS,
    )

    result = await session.execute(text("SELECT 1"))

    assert result.scalar() == 1


@pytest.mark.asyncio
async def test_duplicate_event_is_reported(
    session: AsyncSession,
    message_factory: Callable[..., LeadReceivedMessage],
) -> None:
    repository = MySQLLeadRepository(session)
    message = message_factory(transaction_id=f"tx-{uuid4().hex}")

    first = await repository.insert_lead(message, lag_seconds=LAG_SECONDS)
    second = await repository.insert_lead(message, lag_seconds=LAG_SECONDS)

    assert first[0] == second[0]
    assert first[1] == second[1]
    assert first[2] is True
    assert second[2] is False
