from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.application.errors import PermanentLeadError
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

EXPECTED_LAG_SECONDS = 30


class TestMySQLLeadRepository:
    def setup_method(self) -> None:
        self.session = AsyncMock()

        self.repository = MySQLLeadRepository(
            session=self.session,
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
                transaction_time=transaction_time
                or datetime(
                    2026,
                    6,
                    10,
                    12,
                    30,
                    tzinfo=UTC,
                ),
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

    def _mock_result(
        self,
        row: SimpleNamespace | None = None,
        is_new_event: bool = True,
    ) -> MagicMock:
        result_proxy = MagicMock()
        result_proxy.fetchall.return_value = [
            row
            or SimpleNamespace(
                lead_id=1,
                order_id=10,
                is_new_event=is_new_event,
            )
        ]
        self.session.execute.return_value = result_proxy
        return result_proxy

    @pytest.mark.asyncio
    async def test_should_insert_lead_and_return_ids(
        self,
    ) -> None:
        result_proxy = self._mock_result()

        result = await self.repository.insert_lead(
            message=self.message,
            lag_seconds=15,
        )

        assert result == (1, 10, True)

        self.session.execute.assert_awaited_once()
        result_proxy.fetchall.assert_called_once_with()
        result_proxy.close.assert_called_once_with()
        result_proxy.fetchone.assert_not_called()

    @pytest.mark.asyncio
    async def test_should_return_false_when_event_is_duplicate(
        self,
    ) -> None:
        self._mock_result(is_new_event=False)

        result = await self.repository.insert_lead(
            message=self.message,
            lag_seconds=15,
        )

        assert result == (1, 10, False)

    @pytest.mark.asyncio
    async def test_should_send_expected_parameters_to_stored_procedure(
        self,
    ) -> None:
        self._mock_result()

        await self.repository.insert_lead(
            message=self.message,
            lag_seconds=30,
        )

        _, params = self.session.execute.await_args.args

        assert params["name"] == "Alfredo Morais"
        assert params["email"] == "alfredo@email.com"
        assert params["phone"] == "5519999999999"
        assert params["phone_valid"] is True
        assert params["gateway"] == "gateway"
        assert params["transaction_id"] == "tx-123"
        assert params["product_name"] == "Curso Python"
        assert params["amount"] == Decimal("99.90")
        assert params["event"] == "order.approved"
        assert params["correlation_id"] == "corr-123"
        assert params["lag_seconds"] == EXPECTED_LAG_SECONDS

        assert params["transaction_time"] == datetime(
            2026,
            6,
            10,
            12,
            30,
        )

    @pytest.mark.asyncio
    async def test_should_convert_transaction_time_offset_to_utc(
        self,
    ) -> None:
        self._mock_result()
        minus_five = timezone(timedelta(hours=-5))
        message = self._build_message(
            transaction_time=datetime(
                2026,
                5,
                4,
                19,
                30,
                37,
                tzinfo=minus_five,
            )
        )

        await self.repository.insert_lead(
            message=message,
            lag_seconds=10,
        )

        _, params = self.session.execute.await_args.args

        assert params["transaction_time"] == datetime(
            2026,
            5,
            5,
            0,
            30,
            37,
        )

    @pytest.mark.asyncio
    async def test_should_store_null_phone_when_invalid(
        self,
    ) -> None:
        self._mock_result()
        message = self._build_message(
            phone_valid=False,
            normalized_phone=None,
        )

        await self.repository.insert_lead(
            message=message,
            lag_seconds=10,
        )

        _, params = self.session.execute.await_args.args

        assert params["phone"] is None
        assert params["phone_valid"] is False

    @pytest.mark.asyncio
    async def test_should_reject_naive_transaction_time(
        self,
    ) -> None:
        message = self._build_message(
            transaction_time=datetime(2026, 6, 10, 12, 30)
        )

        with pytest.raises(ValueError, match="timezone-aware"):
            await self.repository.insert_lead(
                message=message,
                lag_seconds=10,
            )

        self.session.execute.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_should_raise_exception_when_sp_returns_no_rows(
        self,
    ) -> None:
        result_proxy = MagicMock()
        result_proxy.fetchall.return_value = []
        self.session.execute.return_value = result_proxy

        with pytest.raises(
            PermanentLeadError,
            match=("Stored procedure sp_insert_lead did not return a result"),
        ):
            await self.repository.insert_lead(
                message=self.message,
                lag_seconds=10,
            )

        self.session.execute.assert_awaited_once()
        result_proxy.fetchall.assert_called_once_with()
        result_proxy.close.assert_called_once_with()

    @pytest.mark.asyncio
    async def test_should_propagate_execute_exception(
        self,
    ) -> None:
        self.session.execute.side_effect = RuntimeError(
            "database error",
        )

        with pytest.raises(
            RuntimeError,
            match="database error",
        ):
            await self.repository.insert_lead(
                message=self.message,
                lag_seconds=10,
            )

        self.session.execute.assert_awaited_once()
