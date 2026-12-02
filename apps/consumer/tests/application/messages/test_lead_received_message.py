from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from src.application.errors import PermanentLeadError
from src.application.messages.lead_received_message import (
    LeadBody,
    LeadCustomer,
    LeadPayment,
    LeadProduct,
    LeadReceivedMessage,
)


class TestLeadReceivedMessage:
    @staticmethod
    def _payload() -> dict[str, Any]:
        return {
            "gateway": "gateway_a",
            "headers": {
                "content-type": "application/json",
            },
            "correlation_id": "corr-123",
            "body": {
                "transaction_id": "tx-123",
                "transaction_time": "2026-06-10T12:30:00+00:00",
                "event": "order.approved",
                "idempotency_key": "idem-123",
                "customer": {
                    "first_name": "Alfredo",
                    "last_name": "Morais",
                    "email": "alfredo@email.com",
                    "phone": "+1 (237) 459-4862 ext. 5",
                    "country": "BR",
                    "phone_valid": True,
                    "normalized_phone": "+12374594862",
                    "email_valid": True,
                },
                "product": {
                    "id": "prod-1",
                    "name": "Curso Python",
                    "niche": "education",
                    "quantity": 1,
                },
                "payment": {
                    "status": "approved",
                    "amount_usd": 99.9,
                    "method": "credit_card",
                },
            },
        }

    def test_should_create_message_from_dict(self) -> None:
        result = LeadReceivedMessage.from_dict(self._payload())

        assert isinstance(result, LeadReceivedMessage)
        assert result.gateway == "gateway_a"
        assert result.correlation_id == "corr-123"

        assert isinstance(result.body, LeadBody)
        assert result.body.transaction_id == "tx-123"
        assert result.body.transaction_time == datetime(
            2026,
            6,
            10,
            12,
            30,
            0,
            tzinfo=UTC,
        )
        assert result.body.event == "order.approved"
        assert result.body.idempotency_key == "idem-123"

        assert isinstance(result.body.customer, LeadCustomer)
        assert result.body.customer.first_name == "Alfredo"
        assert result.body.customer.email == "alfredo@email.com"
        assert result.body.customer.phone_valid is True
        assert result.body.customer.normalized_phone == "+12374594862"

        assert isinstance(result.body.product, LeadProduct)
        assert result.body.product.id == "prod-1"
        assert result.body.product.quantity == 1

        assert isinstance(result.body.payment, LeadPayment)
        assert result.body.payment.status == "approved"
        assert result.body.payment.amount_usd == Decimal("99.90")
        assert result.body.payment.method == "credit_card"

    def test_should_keep_transaction_time_aware(self) -> None:
        payload = self._payload()
        payload["body"]["transaction_time"] = "2026-05-04T19:30:37-05:00"

        result = LeadReceivedMessage.from_dict(payload)

        assert result.body.transaction_time == datetime(
            2026,
            5,
            5,
            0,
            30,
            37,
            tzinfo=UTC,
        )
        assert result.body.transaction_time.tzinfo is not None

    def test_should_reject_naive_transaction_time(self) -> None:
        payload = self._payload()
        payload["body"]["transaction_time"] = "2026-05-04T19:30:37"

        with pytest.raises(PermanentLeadError, match="timezone"):
            LeadReceivedMessage.from_dict(payload)

    def test_should_reject_invalid_transaction_time(self) -> None:
        payload = self._payload()
        payload["body"]["transaction_time"] = "not-a-datetime"

        with pytest.raises(PermanentLeadError, match="ISO 8601"):
            LeadReceivedMessage.from_dict(payload)

    def test_should_default_phone_fields_for_legacy_messages(self) -> None:
        payload = self._payload()
        customer = payload["body"]["customer"]
        del customer["phone_valid"]
        del customer["normalized_phone"]
        del customer["email_valid"]

        result = LeadReceivedMessage.from_dict(payload)

        assert result.body.customer.phone_valid is False
        assert result.body.customer.normalized_phone is None
        assert result.body.customer.email_valid is None

    def test_should_treat_null_phone_valid_as_false(self) -> None:
        payload = self._payload()
        payload["body"]["customer"]["phone_valid"] = None

        result = LeadReceivedMessage.from_dict(payload)

        assert result.body.customer.phone_valid is False

    @staticmethod
    def test_amount_accepts_number_and_string() -> None:
        assert LeadPayment.parse_amount(88.6) == Decimal("88.60")
        assert LeadPayment.parse_amount("88.60") == Decimal("88.60")

    def test_should_parse_amount_from_string(self) -> None:
        payload = self._payload()
        payload["body"]["payment"]["amount_usd"] = "88.60"

        result = LeadReceivedMessage.from_dict(payload)

        assert result.body.payment.amount_usd == Decimal("88.60")
