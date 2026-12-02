import os
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.application.messages.lead_received_message import (
    LeadBody,
    LeadCustomer,
    LeadPayment,
    LeadProduct,
    LeadReceivedMessage,
)
from src.application.use_cases.process_lead_received import (
    ProcessLeadReceivedUseCase,
)
from src.domain.entities.distribution_status import DistributionStatusModel
from src.infrastructure.database.mysql_distribution_repository import (
    MySQLDistributionRepository,
)

pytestmark = pytest.mark.integration

CHANNELS = ["SMS", "EMAIL", "CALL_CENTER", "WHATSAPP"]
REQUIRED_ENV = (
    "DATABASE_HOST",
    "DATABASE_USER",
    "DATABASE_PASSWORD",
    "DATABASE_NAME",
    "DATABASE_PORT",
)


@pytest_asyncio.fixture
async def session() -> AsyncGenerator[AsyncSession, None]:
    if not all(os.getenv(name) for name in REQUIRED_ENV):
        pytest.skip("MySQL de integração não configurado")

    from src.infrastructure.database.engine import (  # noqa: PLC0415
        create_engine,
        get_session,
    )

    engine = create_engine()

    try:
        async with get_session(engine) as database_session:
            try:
                await database_session.execute(text("SELECT 1"))
            except SQLAlchemyError as exc:
                pytest.skip(f"MySQL de integração indisponível: {exc}")

            yield database_session
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def order_ids(
    session: AsyncSession,
) -> AsyncGenerator[tuple[int, int], None]:
    suffix = uuid4().hex

    lead_result = await session.execute(
        text("INSERT INTO leads (name, email) VALUES (:name, :email)"),
        {
            "name": "Integration Test",
            "email": f"integration-{suffix}@gex.test",
        },
    )
    lead_id = lead_result.lastrowid

    order_result = await session.execute(
        text(
            "INSERT INTO orders (lead_id, gateway, transaction_id) "
            "VALUES (:lead_id, :gateway, :transaction_id)"
        ),
        {
            "lead_id": lead_id,
            "gateway": "integration",
            "transaction_id": f"tx-{suffix}",
        },
    )
    order_id = order_result.lastrowid

    await session.commit()

    try:
        yield lead_id, order_id
    finally:
        await session.rollback()
        await session.execute(
            text("DELETE FROM distribution_status WHERE order_id = :order_id"),
            {"order_id": order_id},
        )
        await session.execute(
            text("DELETE FROM orders WHERE id = :order_id"),
            {"order_id": order_id},
        )
        await session.execute(
            text("DELETE FROM leads WHERE id = :lead_id"),
            {"lead_id": lead_id},
        )
        await session.commit()


def _build_message() -> LeadReceivedMessage:
    return LeadReceivedMessage(
        gateway="integration",
        headers={},
        correlation_id=f"corr-{uuid4().hex}",
        body=LeadBody(
            transaction_id=f"tx-{uuid4().hex}",
            transaction_time=datetime.now(UTC),
            event="order.approved",
            idempotency_key=f"idem-{uuid4().hex}",
            customer=LeadCustomer(
                first_name="Integration",
                last_name="Test",
                email="integration@gex.test",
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


class _StaticLeadRepository:
    def __init__(self, lead_id: int, order_id: int) -> None:
        self._lead_id = lead_id
        self._order_id = order_id

    async def insert_lead(
        self,
        message: LeadReceivedMessage,
        lag_seconds: int,
    ) -> tuple[int, int, bool]:
        return self._lead_id, self._order_id, True


class _RecordingPublisher:
    def __init__(self, fail_on_call: int | None = None) -> None:
        self.fail_on_call = fail_on_call
        self.calls: list[tuple[str, dict]] = []

    async def publish(self, routing_key: str, payload: dict) -> None:
        self.calls.append((routing_key, payload))

        if self.fail_on_call == len(self.calls):
            raise RuntimeError("publish failed")


async def _count_distributions(
    session: AsyncSession,
    order_id: int,
) -> int:
    result = await session.execute(
        select(func.count())
        .select_from(DistributionStatusModel)
        .where(DistributionStatusModel.order_id == order_id)
    )
    return result.scalar_one()


@pytest.mark.asyncio
async def test_create_missing_is_idempotent(
    session: AsyncSession,
    order_ids: tuple[int, int],
) -> None:
    _, order_id = order_ids
    repository = MySQLDistributionRepository(session)

    first = await repository.create_missing(order_id, CHANNELS, "PENDING")
    second = await repository.create_missing(order_id, CHANNELS, "PENDING")

    assert first == CHANNELS
    assert second == []
    assert await _count_distributions(session, order_id) == len(CHANNELS)


@pytest.mark.asyncio
async def test_duplicate_order_channel_raises_1062(
    session: AsyncSession,
    order_ids: tuple[int, int],
) -> None:
    _, order_id = order_ids
    repository = MySQLDistributionRepository(session)

    await repository.create_missing(order_id, CHANNELS, "PENDING")

    session.add(
        DistributionStatusModel(
            order_id=order_id,
            channel="SMS",
            status="PENDING",
            lag_seconds=0,
        )
    )

    with pytest.raises(IntegrityError) as exc_info:
        await session.flush()

    assert "1062" in str(exc_info.value)

    await session.rollback()


@pytest.mark.asyncio
async def test_execute_twice_keeps_four_distributions(
    session: AsyncSession,
    order_ids: tuple[int, int],
) -> None:
    lead_id, order_id = order_ids
    message = _build_message()
    use_case = ProcessLeadReceivedUseCase(
        lead_repository=_StaticLeadRepository(lead_id, order_id),
        distribution_repository=MySQLDistributionRepository(session),
        publisher=_RecordingPublisher(),
    )

    await use_case.execute(message)
    await use_case.execute(message)

    assert await _count_distributions(session, order_id) == len(CHANNELS)


@pytest.mark.asyncio
async def test_failure_after_distribution_does_not_duplicate_rows(
    session: AsyncSession,
    order_ids: tuple[int, int],
) -> None:
    lead_id, order_id = order_ids
    message = _build_message()
    use_case = ProcessLeadReceivedUseCase(
        lead_repository=_StaticLeadRepository(lead_id, order_id),
        distribution_repository=MySQLDistributionRepository(session),
        publisher=_RecordingPublisher(fail_on_call=3),
    )

    with pytest.raises(RuntimeError, match="publish failed"):
        await use_case.execute(message)

    retry_use_case = ProcessLeadReceivedUseCase(
        lead_repository=_StaticLeadRepository(lead_id, order_id),
        distribution_repository=MySQLDistributionRepository(session),
        publisher=_RecordingPublisher(fail_on_call=1),
    )

    with pytest.raises(RuntimeError, match="publish failed"):
        await retry_use_case.execute(message)

    assert await _count_distributions(session, order_id) == len(CHANNELS)
