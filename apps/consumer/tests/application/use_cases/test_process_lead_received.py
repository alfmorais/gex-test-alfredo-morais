from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest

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
from src.domain.entities.distribution_status import (
    DistributionStatus,
)
from src.domain.enum.distribution_channel import CHANNEL_QUEUES

EXPECTED_LAG_SECONDS = 1800
EXPECTED_LEAD_ID = 1
EXPECTED_ORDER_ID = 10
EXPECTED_EXECUTIONS = 2


class TestProcessLeadReceivedUseCase:
    def setup_method(self) -> None:
        self.lead_repository = AsyncMock()
        self.distribution_repository = AsyncMock()
        self.publisher = AsyncMock()

        self.use_case = ProcessLeadReceivedUseCase(
            lead_repository=self.lead_repository,
            distribution_repository=self.distribution_repository,
            publisher=self.publisher,
        )

        self.all_channels = [channel.value for channel in CHANNEL_QUEUES]
        self.distribution_repository.create_missing.return_value = (
            self.all_channels
        )

        self.message = self._build_message()

    @staticmethod
    def _build_message(
        transaction_time: datetime | None = None,
        phone_valid: bool = True,
        normalized_phone: str | None = "5519999999999",
    ) -> LeadReceivedMessage:
        return LeadReceivedMessage(
            gateway="gateway",
            headers={},
            correlation_id="corr-123",
            body=LeadBody(
                transaction_id="tx-123",
                transaction_time=transaction_time or datetime.now(UTC),
                event="order.approved",
                idempotency_key="idem-123",
                customer=LeadCustomer(
                    first_name="Alfredo",
                    last_name="Morais",
                    email="alfredo@email.com",
                    phone="5519999999999",
                    country="BR",
                    phone_valid=phone_valid,
                    normalized_phone=normalized_phone,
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

    @pytest.mark.asyncio
    async def test_should_execute_flow(self) -> None:
        self.lead_repository.insert_lead.return_value = (
            EXPECTED_LEAD_ID,
            EXPECTED_ORDER_ID,
            True,
        )

        await self.use_case.execute(self.message)

        self.lead_repository.insert_lead.assert_awaited_once()
        self.distribution_repository.create_missing.assert_awaited_once_with(
            order_id=EXPECTED_ORDER_ID,
            channels=self.all_channels,
            status=DistributionStatus.PENDING.value,
        )

        assert self.publisher.publish.await_count == len(CHANNEL_QUEUES)

    @pytest.mark.asyncio
    async def test_should_call_store_procedure(self) -> None:
        self.lead_repository.insert_lead.return_value = (
            EXPECTED_LEAD_ID,
            EXPECTED_ORDER_ID,
            True,
        )

        (
            lead_id,
            order_id,
            is_new_event,
        ) = await self.use_case.call_store_procedure(self.message)

        assert lead_id == EXPECTED_LEAD_ID
        assert order_id == EXPECTED_ORDER_ID
        assert is_new_event is True

        self.lead_repository.insert_lead.assert_awaited_once()

        kwargs = self.lead_repository.insert_lead.await_args.kwargs

        assert kwargs["message"] == self.message
        assert isinstance(kwargs["lag_seconds"], int)

    @pytest.mark.asyncio
    async def test_lag_is_equal_for_same_instant_in_any_offset(self) -> None:
        fixed_now = datetime(2026, 5, 5, 1, 0, tzinfo=UTC)
        minus_five = timezone(timedelta(hours=-5))
        first_message = self._build_message(
            transaction_time=datetime(2026, 5, 4, 19, 30, tzinfo=minus_five)
        )
        second_message = self._build_message(
            transaction_time=datetime(2026, 5, 5, 0, 30, tzinfo=UTC)
        )

        self.lead_repository.insert_lead.return_value = (
            EXPECTED_LEAD_ID,
            EXPECTED_ORDER_ID,
            True,
        )

        with patch(
            "src.application.use_cases.process_lead_received.utc_now",
            return_value=fixed_now,
        ):
            await self.use_case.call_store_procedure(first_message)
            first_lag = self.lead_repository.insert_lead.await_args.kwargs[
                "lag_seconds"
            ]

            await self.use_case.call_store_procedure(second_message)
            second_lag = self.lead_repository.insert_lead.await_args.kwargs[
                "lag_seconds"
            ]

        assert first_lag == second_lag == EXPECTED_LAG_SECONDS

    @pytest.mark.asyncio
    async def test_should_create_distribution(self) -> None:
        created = await self.use_case.create_distribution(
            message=self.message,
            order_id=EXPECTED_ORDER_ID,
        )

        self.distribution_repository.create_missing.assert_awaited_once_with(
            order_id=EXPECTED_ORDER_ID,
            channels=self.all_channels,
            status=DistributionStatus.PENDING.value,
        )

        assert created == self.all_channels

    @pytest.mark.asyncio
    async def test_should_not_recreate_existing_distribution(self) -> None:
        self.distribution_repository.create_missing.side_effect = [
            self.all_channels,
            [],
        ]

        first = await self.use_case.create_distribution(
            message=self.message,
            order_id=EXPECTED_ORDER_ID,
        )
        second = await self.use_case.create_distribution(
            message=self.message,
            order_id=EXPECTED_ORDER_ID,
        )

        assert first == self.all_channels
        assert second == []
        assert (
            self.distribution_repository.create_missing.await_count
            == EXPECTED_EXECUTIONS
        )

    @pytest.mark.asyncio
    async def test_should_publish_event_for_all_channels(self) -> None:
        await self.use_case.publish_event(
            message=self.message,
            order_id=EXPECTED_ORDER_ID,
            lead_id=EXPECTED_LEAD_ID,
        )

        assert self.publisher.publish.await_count == len(CHANNEL_QUEUES)

        calls = self.publisher.publish.await_args_list

        for index, (channel, routing_key) in enumerate(CHANNEL_QUEUES.items()):
            args = calls[index].args

            assert args[0] == routing_key

            payload = args[1]

            assert payload["order_id"] == EXPECTED_ORDER_ID
            assert payload["lead_id"] == EXPECTED_LEAD_ID
            assert payload["channel"] == channel.value
            assert payload["phone"] == "5519999999999"
            assert payload["phone_valid"] is True
            assert payload["correlation_id"] == "corr-123"

    @pytest.mark.asyncio
    async def test_should_publish_invalid_phone_with_flag(self) -> None:
        message = self._build_message(
            phone_valid=False,
            normalized_phone=None,
        )

        await self.use_case.publish_event(
            message=message,
            order_id=EXPECTED_ORDER_ID,
            lead_id=EXPECTED_LEAD_ID,
        )

        for call in self.publisher.publish.await_args_list:
            payload = call.args[1]

            assert payload["phone"] is None
            assert payload["phone_valid"] is False
